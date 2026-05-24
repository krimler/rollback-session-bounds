/// Incarnation identifier (rc, tid) for a branch after rollback.
///
/// Two rollbacks to the same target produce distinct incarnations
/// because their rc values differ. This is the key insight from the paper.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct Incarnation {
    /// Rollback counter (0 = initial epoch, no rollback has occurred)
    pub rc: u32,
    /// Target checkpoint index (0 = initial epoch)
    pub tid: u32,
}

impl Incarnation {
    /// Create the initial-epoch incarnation.
    pub const fn initial() -> Self {
        Incarnation { rc: 0, tid: 0 }
    }

    /// Create a new incarnation after rolling back to the given target.
    pub fn after_rollback(&self, target_id: u32) -> Self {
        Incarnation {
            rc: self.rc + 1,
            tid: target_id,
        }
    }

    /// Whether this is the initial epoch (no rollback has occurred).
    pub fn is_initial(&self) -> bool {
        self.rc == 0
    }

    /// Encode as an integer. 0 = initial epoch.
    pub fn encode(&self, k: u32) -> u32 {
        if self.rc == 0 {
            return 0;
        }
        (self.rc - 1) * k + (self.tid - 1) + 1
    }

    /// Decode from an integer.
    pub fn decode(code: u32, k: u32) -> Self {
        if code == 0 {
            return Self::initial();
        }
        let code = code - 1;
        let rc = code / k + 1;
        let tid = code % k + 1;
        Incarnation { rc, tid }
    }

    /// Per-response metadata cost: ceil(log2(k)) + ceil(log2(R)) bits.
    pub fn encoding_bits(k: u32, max_r: u32) -> u32 {
        ceil_log2(k) + ceil_log2(max_r)
    }

    /// Information-theoretic lower bound: ceil(log2(kR)) bits.
    pub fn lower_bound_bits(k: u32, max_r: u32) -> u32 {
        let universe = k * max_r;
        if universe <= 1 {
            return 0;
        }
        ceil_log2(universe)
    }

    /// Gap between encoding and lower bound (at most 1 bit).
    pub fn encoding_gap(k: u32, max_r: u32) -> u32 {
        Self::encoding_bits(k, max_r) - Self::lower_bound_bits(k, max_r)
    }
}

impl std::fmt::Display for Incarnation {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        if self.is_initial() {
            write!(f, "(0, ⊥)")
        } else {
            write!(f, "({}, {})", self.rc, self.tid)
        }
    }
}

/// Full R-Paxos epoch label (ballot, rc, tid).
/// Only the incarnation (rc, tid) is client-visible metadata.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct EpochLabel {
    pub ballot: u32,
    pub incarnation: Incarnation,
}

impl EpochLabel {
    pub const fn initial() -> Self {
        EpochLabel {
            ballot: 0,
            incarnation: Incarnation::initial(),
        }
    }

    pub fn after_rollback(&self, target_id: u32) -> Self {
        EpochLabel {
            ballot: self.ballot,
            incarnation: self.incarnation.after_rollback(target_id),
        }
    }

    pub fn with_new_ballot(&self, ballot: u32) -> Self {
        EpochLabel {
            ballot,
            incarnation: self.incarnation,
        }
    }
}

impl PartialOrd for EpochLabel {
    fn partial_cmp(&self, other: &Self) -> Option<std::cmp::Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for EpochLabel {
    fn cmp(&self, other: &Self) -> std::cmp::Ordering {
        (self.ballot, self.incarnation.rc).cmp(&(other.ballot, other.incarnation.rc))
    }
}

fn ceil_log2(n: u32) -> u32 {
    if n <= 1 {
        return 0;
    }
    32 - (n - 1).leading_zeros()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_initial() {
        let inc = Incarnation::initial();
        assert_eq!(inc.rc, 0);
        assert_eq!(inc.tid, 0);
        assert!(inc.is_initial());
    }

    #[test]
    fn test_after_rollback() {
        let inc = Incarnation::initial().after_rollback(3);
        assert_eq!(inc.rc, 1);
        assert_eq!(inc.tid, 3);
        assert!(!inc.is_initial());
    }

    #[test]
    fn test_same_target_different_incarnation() {
        let inc = Incarnation::initial();
        let a = inc.after_rollback(5);
        let b = a.after_rollback(5);
        assert_ne!(a, b);
        assert_eq!(a.tid, 5);
        assert_eq!(b.tid, 5);
        assert_eq!(a.rc, 1);
        assert_eq!(b.rc, 2);
    }

    #[test]
    fn test_encoding_bits() {
        // k=16, R=100: ceil(log2(16)) + ceil(log2(100)) = 4 + 7 = 11
        assert_eq!(Incarnation::encoding_bits(16, 100), 11);
    }

    #[test]
    fn test_lower_bound_bits() {
        // k=16, R=100: ceil(log2(1600)) = 11
        assert_eq!(Incarnation::lower_bound_bits(16, 100), 11);
    }

    #[test]
    fn test_encoding_gap_at_most_one() {
        for k in [2, 4, 8, 16, 32, 64, 128, 256] {
            for r in [1, 2, 5, 10, 50, 100, 500, 1000] {
                let gap = Incarnation::encoding_gap(k, r);
                assert!(gap <= 1, "Gap={gap} for k={k}, R={r}");
            }
        }
    }

    #[test]
    fn test_encode_decode_roundtrip() {
        let k = 8;
        for rc in 1..=20 {
            for tid in 1..=k {
                let inc = Incarnation { rc, tid };
                let code = inc.encode(k);
                let decoded = Incarnation::decode(code, k);
                assert_eq!(decoded, inc, "Failed for {:?}", inc);
            }
        }
    }

    #[test]
    fn test_epoch_label_ordering() {
        let e1 = EpochLabel {
            ballot: 1,
            incarnation: Incarnation { rc: 1, tid: 1 },
        };
        let e2 = EpochLabel {
            ballot: 1,
            incarnation: Incarnation { rc: 2, tid: 1 },
        };
        let e3 = EpochLabel {
            ballot: 2,
            incarnation: Incarnation { rc: 1, tid: 1 },
        };
        assert!(e1 < e2);
        assert!(e1 < e3);
        assert!(e2 < e3);
    }
}
