mod billing;
mod tax;
mod util;

use crate::billing::invoice::{Invoice, Line as Item};
use crate::billing::Account;
use crate::tax::*;
use std::collections::HashMap;

fn main() {
    let mut account = Account { id: 1, balance: 0.0 };
    let item = Item { amount: 2.0 };
    let invoice = Invoice::new(vec![item]);
    account.debit(invoice.total());
    let table: TaxTable = TaxTable::default_table();
    table.rate();
    util::helpers::shout("done");
    let shapes: Vec<Box<dyn Shape>> = Vec::new();
    for shape in shapes.iter() {
        shape.area();
        draw(shape.as_ref());
    }
    let counts: HashMap<String, u32> = HashMap::new();
    counts.len();
    helper();
    mystery();
    println!("{}", account.balance);
    Some(1).unwrap();
    generated::thing();
    make_widget!().spin();
}

fn draw(shape: &dyn Shape) -> f64 {
    shape.area()
}

fn helper() -> u32 {
    42
}
