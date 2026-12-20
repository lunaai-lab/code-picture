pub struct TaxTable {
    pub base: f64,
}

impl TaxTable {
    pub fn default_table() -> TaxTable {
        TaxTable { base: 0.2 }
    }

    pub fn rate(&self) -> f64 {
        self.base
    }
}

pub trait Shape {
    fn area(&self) -> f64;

    fn describe(&self) -> String {
        let area = self.area();
        format!("{}", area)
    }
}

pub struct Square {
    pub side: f64,
}

pub struct Circle {
    pub radius: f64,
}

impl Shape for Square {
    fn area(&self) -> f64 {
        self.side * self.side
    }
}

impl Shape for Circle {
    fn area(&self) -> f64 {
        self.radius * self.radius * 3.14
    }
}

pub fn summary(square: &Square) -> String {
    square.describe()
}
