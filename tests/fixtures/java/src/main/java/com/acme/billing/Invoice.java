package com.acme.billing;

import com.acme.tax.TaxTable;
import java.util.List;

public class Invoice extends Document implements Payable {
    private final TaxTable table = new TaxTable();
    private List<Line> lines;

    public Invoice(List<Line> lines) {
        super("invoice");
        this.lines = lines;
    }

    public double total() {
        double sum = 0;
        for (Line line : lines) {
            sum += line.amount();
        }
        return sum * table.rate("EU") + round(sum);
    }

    public double total(int discount) {
        return total() - discount;
    }

    @Override
    public void pay(Account account) {
        account.debit(total());
        log("paid");
        this.archive();
    }

    static class Line {
        double amount() {
            return 1.0;
        }
    }
}
