use std::collections::HashMap;
use crate::epoch::{Incarnation, EpochLabel};
use crate::client::{OpResult, Response};

/// A recorded application state checkpoint.
#[derive(Debug, Clone)]
pub struct Checkpoint {
    pub id: u32,
    pub state: HashMap<String, String>,
    pub created_at: EpochLabel,
    pub log_position: usize,
}

/// Replica-side metrics.
#[derive(Debug, Clone, Default)]
pub struct ReplicaStats {
    pub total_requests: u64,
    pub accepted: u64,
    pub rejected_stale: u64,
    pub rollbacks_performed: u64,
}

/// R-Paxos server replica with rejection gate.
#[derive(Debug)]
pub struct Replica {
    pub id: u32,
    pub n_replicas: u32,
    pub k_checkpoints: u32,
    pub state: HashMap<String, String>,
    pub epoch: EpochLabel,
    pub decision_log: Vec<LogEntry>,
    pub checkpoints: HashMap<u32, Checkpoint>,
    pub stats: ReplicaStats,
}

#[derive(Debug, Clone)]
pub enum LogEntry {
    Write { key: String, value: String },
    Rollback { target: u32 },
}

impl Replica {
    pub fn new(id: u32, n_replicas: u32, k_checkpoints: u32) -> Self {
        Replica {
            id,
            n_replicas,
            k_checkpoints,
            state: HashMap::new(),
            epoch: EpochLabel::initial(),
            decision_log: Vec::new(),
            checkpoints: HashMap::new(),
            stats: ReplicaStats::default(),
        }
    }

    pub fn current_incarnation(&self) -> Incarnation {
        self.epoch.incarnation
    }

    /// The rejection gate. Returns true if the operation should proceed.
    pub fn gate(&mut self, client_inc: Incarnation) -> bool {
        self.stats.total_requests += 1;
        if client_inc != self.current_incarnation() {
            self.stats.rejected_stale += 1;
            return false;
        }
        self.stats.accepted += 1;
        true
    }

    pub fn handle_read(&mut self, key: &str, client_inc: Incarnation) -> Response {
        if !self.gate(client_inc) {
            return Response {
                result: OpResult::StaleEpoch,
                value: None,
                incarnation: self.current_incarnation(),
                metadata_bits: 0,
            };
        }
        let value = self.state.get(key).cloned();
        let bits = Incarnation::encoding_bits(self.k_checkpoints, self.epoch.incarnation.rc.max(1));
        Response {
            result: OpResult::Success,
            value,
            incarnation: self.current_incarnation(),
            metadata_bits: bits,
        }
    }

    pub fn handle_write(&mut self, key: &str, value: &str, client_inc: Incarnation) -> Response {
        if !self.gate(client_inc) {
            return Response {
                result: OpResult::StaleEpoch,
                value: None,
                incarnation: self.current_incarnation(),
                metadata_bits: 0,
            };
        }
        self.state.insert(key.to_string(), value.to_string());
        self.decision_log.push(LogEntry::Write {
            key: key.to_string(),
            value: value.to_string(),
        });
        let bits = Incarnation::encoding_bits(self.k_checkpoints, self.epoch.incarnation.rc.max(1));
        Response {
            result: OpResult::Success,
            value: Some("ack".to_string()),
            incarnation: self.current_incarnation(),
            metadata_bits: bits,
        }
    }

    pub fn create_checkpoint(&mut self, id: u32) -> &Checkpoint {
        let cp = Checkpoint {
            id,
            state: self.state.clone(),
            created_at: self.epoch,
            log_position: self.decision_log.len(),
        };
        self.checkpoints.insert(id, cp);

        // Evict oldest if over capacity
        while self.checkpoints.len() > self.k_checkpoints as usize {
            if let Some(&min_id) = self.checkpoints.keys().min() {
                self.checkpoints.remove(&min_id);
            }
        }
        self.checkpoints.get(&id).unwrap()
    }

    pub fn execute_rollback(&mut self, target_id: u32) -> Result<Incarnation, String> {
        let cp = self.checkpoints.get(&target_id)
            .ok_or_else(|| format!("Checkpoint {} not found", target_id))?
            .clone();

        self.state = cp.state;
        self.epoch = self.epoch.after_rollback(target_id);
        self.decision_log.push(LogEntry::Rollback { target: target_id });
        self.stats.rollbacks_performed += 1;
        Ok(self.current_incarnation())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_gate_accepts_matching() {
        let mut r = Replica::new(0, 3, 4);
        assert!(r.gate(Incarnation::initial()));
        assert_eq!(r.stats.accepted, 1);
    }

    #[test]
    fn test_gate_rejects_mismatched() {
        let mut r = Replica::new(0, 3, 4);
        let stale = Incarnation { rc: 1, tid: 2 };
        assert!(!r.gate(stale));
        assert_eq!(r.stats.rejected_stale, 1);
    }

    #[test]
    fn test_rollback_restores_state() {
        let mut r = Replica::new(0, 3, 4);
        r.state.insert("x".into(), "10".into());
        r.create_checkpoint(1);
        r.state.insert("x".into(), "50".into());

        let inc = r.execute_rollback(1).unwrap();
        assert_eq!(inc, Incarnation { rc: 1, tid: 1 });
        assert_eq!(r.state.get("x").unwrap(), "10");
    }

    #[test]
    fn test_multiple_rollbacks_same_target() {
        let mut r = Replica::new(0, 3, 4);
        r.state.insert("x".into(), "10".into());
        r.create_checkpoint(1);

        let inc1 = r.execute_rollback(1).unwrap();
        r.state.insert("x".into(), "100".into());
        let inc2 = r.execute_rollback(1).unwrap();

        assert_ne!(inc1, inc2);
        assert_eq!(inc1.tid, inc2.tid);
        assert_eq!(inc1.rc, 1);
        assert_eq!(inc2.rc, 2);
    }

    #[test]
    fn test_gate_rejects_after_rollback() {
        let mut r = Replica::new(0, 3, 4);
        r.state.insert("x".into(), "10".into());
        r.create_checkpoint(1);
        let old = r.current_incarnation();
        r.execute_rollback(1).unwrap();
        assert!(!r.gate(old));
    }

    #[test]
    fn test_rollback_invalid_checkpoint() {
        let mut r = Replica::new(0, 3, 4);
        assert!(r.execute_rollback(999).is_err());
    }

    #[test]
    fn test_checkpoint_eviction() {
        let mut r = Replica::new(0, 3, 3);
        r.state.insert("a".into(), "1".into());
        r.create_checkpoint(1);
        r.state.insert("a".into(), "2".into());
        r.create_checkpoint(2);
        r.state.insert("a".into(), "3".into());
        r.create_checkpoint(3);
        r.state.insert("a".into(), "4".into());
        r.create_checkpoint(4);

        assert!(!r.checkpoints.contains_key(&1));
        assert!(r.checkpoints.contains_key(&4));
    }
}
