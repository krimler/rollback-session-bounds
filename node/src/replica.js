import { Incarnation, EpochLabel } from './epoch.js';
import { OpResult } from './client.js';

export class Replica {
  constructor(id, nReplicas, kCheckpoints) {
    this.id = id;
    this.nReplicas = nReplicas;
    this.kCheckpoints = kCheckpoints;
    this.state = new Map();
    this.epoch = EpochLabel.initial();
    this.decisionLog = [];
    this.checkpoints = new Map();
    this.stats = {
      totalRequests: 0,
      accepted: 0,
      rejectedStale: 0,
      rollbacksPerformed: 0,
    };
  }

  currentIncarnation() {
    return this.epoch.incarnation;
  }

  gate(clientIncarnation) {
    this.stats.totalRequests++;
    if (!clientIncarnation.equals(this.currentIncarnation())) {
      this.stats.rejectedStale++;
      return false;
    }
    this.stats.accepted++;
    return true;
  }

  handleRead(key, clientIncarnation) {
    if (!this.gate(clientIncarnation)) {
      return {
        result: OpResult.STALE_EPOCH,
        value: null,
        incarnation: this.currentIncarnation(),
      };
    }
    return {
      result: OpResult.SUCCESS,
      value: this.state.get(key) ?? null,
      incarnation: this.currentIncarnation(),
      metadataBits: Incarnation.encodingBits(
        this.kCheckpoints, Math.max(1, this.epoch.incarnation.rc)
      ),
    };
  }

  handleWrite(key, value, clientIncarnation) {
    if (!this.gate(clientIncarnation)) {
      return {
        result: OpResult.STALE_EPOCH,
        value: null,
        incarnation: this.currentIncarnation(),
      };
    }
    this.state.set(key, value);
    this.decisionLog.push({ type: 'write', key, value });
    return {
      result: OpResult.SUCCESS,
      value: 'ack',
      incarnation: this.currentIncarnation(),
      metadataBits: Incarnation.encodingBits(
        this.kCheckpoints, Math.max(1, this.epoch.incarnation.rc)
      ),
    };
  }

  createCheckpoint(id) {
    const cp = {
      id,
      state: new Map(this.state),
      createdAt: this.epoch,
      logPosition: this.decisionLog.length,
    };
    this.checkpoints.set(id, cp);

    while (this.checkpoints.size > this.kCheckpoints) {
      const minKey = Math.min(...this.checkpoints.keys());
      this.checkpoints.delete(minKey);
    }
    return cp;
  }

  executeRollback(targetId) {
    const cp = this.checkpoints.get(targetId);
    if (!cp) throw new Error(`Checkpoint ${targetId} not found`);

    this.state = new Map(cp.state);
    this.epoch = this.epoch.afterRollback(targetId);
    this.decisionLog.push({ type: 'rollback', target: targetId });
    this.stats.rollbacksPerformed++;
    return this.currentIncarnation();
  }
}
