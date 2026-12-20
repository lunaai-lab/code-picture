pub mod invoice;

use crate::util::helpers;

#[derive(Clone, Debug)]
pub struct Account {
    pub id: u32,
    pub balance: f64,
}

impl Account {
    pub fn debit(&mut self, amount: f64) {
        self.balance -= amount;
        self.audit();
        helpers::shout("debit");
    }

    fn audit(&self) -> bool {
        self.clone();
        true
    }
}
