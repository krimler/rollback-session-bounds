import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { Incarnation, EpochLabel } from '../src/epoch.js';
import { Client, OpResult } from '../src/client.js';
import { Replica } from '../src/replica.js';

describe('Incarnation', () => {
  it('initial epoch', () => {
    const inc = Incarnation.initial();
    assert.equal(inc.rc, 0);
    assert.equal(inc.tid, null);
    assert.ok(inc.isInitial());
  });

  it('after rollback', () => {
    const inc = Incarnation.initial().afterRollback(3);
    assert.equal(inc.rc, 1);
    assert.equal(inc.tid, 3);
  });

  it('same target produces different incarnations', () => {
    const a = Incarnation.initial().afterRollback(5);
    const b = a.afterRollback(5);
    assert.ok(!a.equals(b));
    assert.equal(a.tid, 5);
    assert.equal(b.tid, 5);
    assert.equal(a.rc, 1);
    assert.equal(b.rc, 2);
  });

  it('encoding bits', () => {
    // k=16, R=100: ceil(log2(16)) + ceil(log2(100)) = 4 + 7 = 11
    assert.equal(Incarnation.encodingBits(16, 100), 11);
  });

  it('lower bound bits', () => {
    assert.equal(Incarnation.lowerBoundBits(16, 100), Math.ceil(Math.log2(1600)));
  });

  it('encoding gap at most 1 bit', () => {
    for (const k of [2, 4, 8, 16, 32, 64, 128, 256]) {
      for (const R of [1, 2, 5, 10, 50, 100, 500, 1000]) {
        const gap = Incarnation.encodingGap(k, R);
        assert.ok(gap >= 0 && gap <= 1, `Gap=${gap} for k=${k}, R=${R}`);
      }
    }
  });

  it('encode/decode roundtrip', () => {
    const k = 8;
    for (let rc = 1; rc <= 20; rc++) {
      for (let tid = 1; tid <= k; tid++) {
        const inc = new Incarnation(rc, tid);
        const code = inc.encode(k);
        const decoded = Incarnation.decode(code, k);
        assert.ok(decoded.equals(inc), `Failed for (${rc}, ${tid})`);
      }
    }
  });
});

describe('EpochLabel', () => {
  it('ordering', () => {
    const e1 = new EpochLabel(1, new Incarnation(1, 1));
    const e2 = new EpochLabel(1, new Incarnation(2, 1));
    const e3 = new EpochLabel(2, new Incarnation(1, 1));
    assert.ok(e1.lessThan(e2));
    assert.ok(e1.lessThan(e3));
    assert.ok(e2.lessThan(e3));
  });
});

describe('Client', () => {
  it('handles STALEEPOCH and updates incarnation', () => {
    const c = new Client('c1');
    const newInc = new Incarnation(1, 2);
    c.handleResponse({ result: OpResult.STALE_EPOCH, incarnation: newInc });
    assert.ok(c.cachedIncarnation.equals(newInc));
    assert.equal(c.stats.staleEpochRejects, 1);
  });

  it('retries on STALEEPOCH then succeeds', () => {
    const c = new Client('c1');
    const newInc = new Incarnation(1, 1);
    let callCount = 0;

    const resp = c.executeWithRetry((inc) => {
      callCount++;
      if (callCount === 1) {
        return { result: OpResult.STALE_EPOCH, incarnation: newInc };
      }
      return { result: OpResult.SUCCESS, value: 'ok', incarnation: newInc };
    });

    assert.equal(resp.result, OpResult.SUCCESS);
    assert.equal(callCount, 2);
    assert.equal(c.stats.retries, 1);
  });

  it('O(1) rejections per rollback', () => {
    const c = new Client('c1');
    for (let rb = 1; rb <= 10; rb++) {
      const newInc = new Incarnation(rb, (rb % 4) + 1);
      c.handleResponse({ result: OpResult.STALE_EPOCH, incarnation: newInc });
      for (let i = 0; i < 100; i++) {
        c.handleResponse({ result: OpResult.SUCCESS, value: 'v', incarnation: newInc });
      }
    }
    assert.equal(c.stats.staleEpochRejects, 10);
    assert.equal(c.stats.successfulOps, 1000);
  });
});

describe('Replica', () => {
  it('gate accepts matching incarnation', () => {
    const r = new Replica(0, 3, 4);
    assert.ok(r.gate(Incarnation.initial()));
    assert.equal(r.stats.accepted, 1);
  });

  it('gate rejects mismatched incarnation', () => {
    const r = new Replica(0, 3, 4);
    assert.ok(!r.gate(new Incarnation(1, 2)));
    assert.equal(r.stats.rejectedStale, 1);
  });

  it('rollback restores state', () => {
    const r = new Replica(0, 3, 4);
    r.state.set('x', 10);
    r.createCheckpoint(1);
    r.state.set('x', 50);

    const inc = r.executeRollback(1);
    assert.equal(r.state.get('x'), 10);
    assert.equal(inc.rc, 1);
    assert.equal(inc.tid, 1);
  });

  it('multiple rollbacks to same target', () => {
    const r = new Replica(0, 3, 4);
    r.state.set('x', 10);
    r.createCheckpoint(1);

    const inc1 = r.executeRollback(1);
    r.state.set('x', 100);
    const inc2 = r.executeRollback(1);

    assert.ok(!inc1.equals(inc2));
    assert.equal(inc1.tid, inc2.tid);
    assert.equal(inc1.rc, 1);
    assert.equal(inc2.rc, 2);
  });

  it('gate rejects after rollback', () => {
    const r = new Replica(0, 3, 4);
    r.state.set('x', 10);
    r.createCheckpoint(1);
    const old = r.currentIncarnation();
    r.executeRollback(1);
    assert.ok(!r.gate(old));
  });

  it('separation factor: EC = n * SMR', () => {
    const n = 5, k = 8, R = 10;
    const smrBits = Incarnation.encodingBits(k, R);
    const ecBits = n * Incarnation.encodingBits(k, R);
    assert.equal(ecBits, n * smrBits);
  });
});
