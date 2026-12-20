package com.acme.billing;

public class Account {
    public void debit(double amount) {
        audit(amount);
    }

    private void audit(double amount) {
        String text = String.valueOf(amount);
        text.trim();
    }
}
