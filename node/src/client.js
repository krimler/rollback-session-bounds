import { Incarnation } from './epoch.js';

export const OpResult = Object.freeze({
  SUCCESS: 'success',
  STALE_EPOCH: 'stale_epoch',
  TIMEOUT: 'timeout',
});

export class Client {
  constructor(id, { maxRetries = 3 } = {}) {
    this.id = id;
    this.maxRetries = maxRetries;
    this.cachedIncarnation = Incarnation.initial();
    this.stats = {
      totalOps: 0,
      successfulOps: 0,
      staleEpochRejects: 0,
      retries: 0,
      rollbacksWitnessed: 0,
    };
  }

  get rejectionRate() {
    if (this.stats.totalOps === 0) return 0;
    return this.stats.staleEpochRejects / this.stats.totalOps;
  }

  get effectiveThroughput() {
    if (this.stats.totalOps === 0) return 0;
    return this.stats.successfulOps / this.stats.totalOps;
  }

  handleResponse(response) {
    this.stats.totalOps++;

    if (response.result === OpResult.SUCCESS) {
      this.stats.successfulOps++;
      if (response.incarnation) {
        this._maybeUpdateIncarnation(response.incarnation);
      }
      return OpResult.SUCCESS;
    }

    if (response.result === OpResult.STALE_EPOCH) {
      this.stats.staleEpochRejects++;
      if (response.incarnation) {
        this._maybeUpdateIncarnation(response.incarnation);
      }
      return OpResult.STALE_EPOCH;
    }

    return response.result;
  }

  _maybeUpdateIncarnation(newInc) {
    if (!newInc.equals(this.cachedIncarnation)) {
      this.cachedIncarnation = newInc;
      this.stats.rollbacksWitnessed++;
    }
  }

  executeWithRetry(operationFn) {
    let response;
    for (let attempt = 0; attempt <= this.maxRetries; attempt++) {
      response = operationFn(this.cachedIncarnation);
      const result = this.handleResponse(response);

      if (result === OpResult.SUCCESS) return response;
      if (result === OpResult.STALE_EPOCH) {
        if (attempt < this.maxRetries) {
          this.stats.retries++;
        }
        continue;
      }
      return response;
    }
    return response;
  }
}
