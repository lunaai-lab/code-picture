package com.acme.app;

import com.acme.billing.*;
import static com.acme.app.Util.shout;
import java.util.ArrayList;

public class Main {
    public static void main(String[] args) {
        var invoice = new Invoice(new ArrayList<>());
        Account account = new Account();
        invoice.pay(account);
        shout("done");
        Util.helper();
        args.toString();
        find().reconcile();
        new Main().mystery().go();
    }

    static Ledger find() {
        return new Ledger();
    }

    Ledger mystery() {
        return null;
    }
}
