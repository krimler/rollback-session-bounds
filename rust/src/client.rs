use crate::epoch::Incarnation;

/// Result of a client operation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OpResult {
    Success,
    StaleEpoch,
    Timeout,
}

/// Server response to a client operation.
#[derive(Debug, Clone)]
pub struct Response {
    pub result: OpResult,
    pub value: Option<String>,
    pub incarnation: Incarnation,
    pub metadata_bits: u32,
}

/// Session-level statistics for empirical analysis.
#[derive(Debug, Clone, Default)]
pub struct SessionStats {
    pub total_ops: u64,
    pub successful_ops: u64,
    pub stale_epoch_rejects: u64,
    pub retries: u64,
    pub rollbacks_witnessed: u64,
}

impl SessionStats {
    pub fn rejection_rate(&self) -> f64 {
        if self.total_ops == 0 {
            return 0.0;
        }
        self.stale_epoch_rejects as f64 / self.total_ops as f64
    }

    pub fn effective_throughput(&self) -> f64 {
        if self.total_ops == 0 {
            return 0.0;
        }
        self.successful_ops as f64 / self.total_ops as f64
    }
}

/// R-Paxos client with epoch caching and STALEEPOCH retry.
#[derive(Debug)]
pub struct Client {
    pub id: String,
    pub max_retries: u32,
    pub cached_incarnation: Incarnation,
    pub stats: SessionStats,
}

impl Client {
    pub fn new(id: impl Into<String>, max_retries: u32) -> Self {
        Client {
            id: id.into(),
            max_retries,
            cached_incarnation: Incarnation::initial(),
            stats: SessionStats::default(),
        }
    }

    /// Process a server response, updating cached incarnation on STALEEPOCH.
    pub fn handle_response(&mut self, resp: &Response) -> OpResult {
        self.stats.total_ops += 1;

        match resp.result {
            OpResult::Success => {
                self.stats.successful_ops += 1;
                self.maybe_update_incarnation(resp.incarnation);
            }
            OpResult::StaleEpoch => {
                self.stats.stale_epoch_rejects += 1;
                self.maybe_update_incarnation(resp.incarnation);
            }
            OpResult::Timeout => {}
        }

        resp.result
    }

    fn maybe_update_incarnation(&mut self, new_inc: Incarnation) {
        if new_inc != self.cached_incarnation {
            self.cached_incarnation = new_inc;
            self.stats.rollbacks_witnessed += 1;
        }
    }

    /// Execute an operation with automatic STALEEPOCH retry.
    pub fn execute_with_retry<F>(&mut self, mut op: F) -> Response
    where
        F: FnMut(Incarnation) -> Response,
    {
        let mut resp = Response {
            result: OpResult::Timeout,
            value: None,
            incarnation: Incarnation::initial(),
            metadata_bits: 0,
        };

        for attempt in 0..=self.max_retries {
            resp = op(self.cached_incarnation);
            let result = self.handle_response(&resp);

            match result {
                OpResult::Success => return resp,
                OpResult::StaleEpoch => {
                    if attempt < self.max_retries {
                        self.stats.retries += 1;
                    }
                    continue;
                }
                _ => return resp,
            }
        }

        resp
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_handle_success() {
        let mut c = Client::new("c1", 3);
        let resp = Response {
            result: OpResult::Success,
            value: Some("hello".into()),
            incarnation: Incarnation::initial(),
            metadata_bits: 0,
        };
        let result = c.handle_response(&resp);
        assert_eq!(result, OpResult::Success);
        assert_eq!(c.stats.successful_ops, 1);
    }

    #[test]
    fn test_handle_stale_updates_incarnation() {
        let mut c = Client::new("c1", 3);
        let new_inc = Incarnation { rc: 1, tid: 2 };
        let resp = Response {
            result: OpResult::StaleEpoch,
            value: None,
            incarnation: new_inc,
            metadata_bits: 0,
        };
        c.handle_response(&resp);
        assert_eq!(c.cached_incarnation, new_inc);
        assert_eq!(c.stats.stale_epoch_rejects, 1);
        assert_eq!(c.stats.rollbacks_witnessed, 1);
    }

    #[test]
    fn test_retry_succeeds_after_stale() {
        let mut c = Client::new("c1", 3);
        let new_inc = Incarnation { rc: 1, tid: 1 };
        let mut call_count = 0u32;

        let resp = c.execute_with_retry(|_inc| {
            call_count += 1;
            if call_count == 1 {
                Response {
                    result: OpResult::StaleEpoch,
                    value: None,
                    incarnation: new_inc,
                    metadata_bits: 0,
                }
            } else {
                Response {
                    result: OpResult::Success,
                    value: Some("ok".into()),
                    incarnation: new_inc,
                    metadata_bits: 4,
                }
            }
        });

        assert_eq!(resp.result, OpResult::Success);
        assert_eq!(call_count, 2);
        assert_eq!(c.stats.retries, 1);
    }

    #[test]
    fn test_o1_rejections_per_rollback() {
        let mut c = Client::new("c1", 3);

        for rb in 1..=10u32 {
            let new_inc = Incarnation {
                rc: rb,
                tid: (rb % 4) + 1,
            };
            c.handle_response(&Response {
                result: OpResult::StaleEpoch,
                value: None,
                incarnation: new_inc,
                metadata_bits: 0,
            });
            for _ in 0..100 {
                c.handle_response(&Response {
                    result: OpResult::Success,
                    value: Some("v".into()),
                    incarnation: new_inc,
                    metadata_bits: 0,
                });
            }
        }

        assert_eq!(c.stats.stale_epoch_rejects, 10);
        assert_eq!(c.stats.successful_ops, 1000);
    }
}
