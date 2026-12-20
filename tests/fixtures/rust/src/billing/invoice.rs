use super::Account;
use crate::tax::TaxTable;

pub struct Line {
    pub amount: f64,
}

pub struct Invoice {
    lines: Vec<Line>,
    table: TaxTable,
}

impl Invoice {
    pub fn new(lines: Vec<Line>) -> Self {
        Self { lines, table: TaxTable::default_table() }
    }

    pub fn total(&self) -> f64 {
        let base: f64 = self.lines.iter().map(|l| l.amount).sum();
        base * self.table.rate() + Self::fee()
    }

    fn fee() -> f64 {
        Invoice::round(0.5)
    }

    fn round(value: f64) -> f64 {
        value
    }

    pub fn pay(&self, account: &mut Account) {
        account.debit(self.total());
    }
}
