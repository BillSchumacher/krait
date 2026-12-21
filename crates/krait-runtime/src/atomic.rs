use std::sync::atomic::{AtomicI64 as StdAtomic, Ordering as StdOrd};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Ordering {
    Relaxed,
    Acquire,
    Release,
    AcqRel,
    SeqCst,
}

impl Ordering {
    pub fn llvm_name(self) -> &'static str {
        match self {
            Ordering::Relaxed => "monotonic",
            Ordering::Acquire => "acquire",
            Ordering::Release => "release",
            Ordering::AcqRel => "acq_rel",
            Ordering::SeqCst => "seq_cst",
        }
    }

    fn to_std(self) -> StdOrd {
        match self {
            Ordering::Relaxed => StdOrd::Relaxed,
            Ordering::Acquire => StdOrd::Acquire,
            Ordering::Release => StdOrd::Release,
            Ordering::AcqRel => StdOrd::AcqRel,
            Ordering::SeqCst => StdOrd::SeqCst,
        }
    }
}

pub struct AtomicI64 {
    inner: StdAtomic,
}

impl AtomicI64 {
    pub fn new(v: i64) -> Self {
        Self {
            inner: StdAtomic::new(v),
        }
    }

    pub fn load(&self, ord: Ordering) -> i64 {
        self.inner.load(ord.to_std())
    }

    pub fn store(&self, v: i64, ord: Ordering) {
        self.inner.store(v, ord.to_std());
    }

    pub fn fetch_add(&self, v: i64, ord: Ordering) -> i64 {
        self.inner.fetch_add(v, ord.to_std())
    }
}
