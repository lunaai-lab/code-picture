package com.acme.billing;

public abstract class Document {
    private final String kind;

    protected Document(String kind) {
        this.kind = kind;
    }

    protected void log(String message) {
        System.out.println(kind + message);
    }

    protected void archive() {
        Archive.store(this);
    }

    protected double round(double value) {
        return Math.round(value);
    }
}
