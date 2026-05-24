/**
 * Incarnation identifier (rc, tid) for a branch after rollback.
 * Two rollbacks to the same target produce distinct incarnations.
 */
export class Incarnation {
  constructor(rc = 0, tid = null) {
    this.rc = rc;
    this.tid = tid;
    Object.freeze(this);
  }

  static initial() {
    return new Incarnation(0, null);
  }

  afterRollback(targetId) {
    return new Incarnation(this.rc + 1, targetId);
  }

  isInitial() {
    return this.rc === 0;
  }

  equals(other) {
    return this.rc === other.rc && this.tid === other.tid;
  }

  encode(k) {
    if (this.rc === 0) return 0;
    return (this.rc - 1) * k + (this.tid - 1) + 1;
  }

  static decode(code, k) {
    if (code === 0) return Incarnation.initial();
    code -= 1;
    const rc = Math.floor(code / k) + 1;
    const tid = (code % k) + 1;
    return new Incarnation(rc, tid);
  }

  static encodingBits(k, maxR) {
    return ceilLog2(k) + ceilLog2(maxR);
  }

  static lowerBoundBits(k, maxR) {
    const universe = k * maxR;
    if (universe <= 1) return 0;
    return ceilLog2(universe);
  }

  static encodingGap(k, maxR) {
    return Incarnation.encodingBits(k, maxR) - Incarnation.lowerBoundBits(k, maxR);
  }

  toString() {
    if (this.isInitial()) return '(0, ⊥)';
    return `(${this.rc}, ${this.tid})`;
  }
}

export class EpochLabel {
  constructor(ballot = 0, incarnation = Incarnation.initial()) {
    this.ballot = ballot;
    this.incarnation = incarnation;
  }

  static initial() {
    return new EpochLabel(0, Incarnation.initial());
  }

  afterRollback(targetId) {
    return new EpochLabel(this.ballot, this.incarnation.afterRollback(targetId));
  }

  withNewBallot(ballot) {
    return new EpochLabel(ballot, this.incarnation);
  }

  lessThan(other) {
    if (this.ballot !== other.ballot) return this.ballot < other.ballot;
    return this.incarnation.rc < other.incarnation.rc;
  }
}

function ceilLog2(n) {
  if (n <= 1) return 0;
  return Math.ceil(Math.log2(n));
}
