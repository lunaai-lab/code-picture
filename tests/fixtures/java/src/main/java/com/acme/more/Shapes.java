package com.acme.more;

import static com.acme.more.Geometry.*;

public class Shapes {
    static final Registry REGISTRY;

    static {
        REGISTRY = new Registry();
        REGISTRY.reset();
    }

    interface Shape extends Comparable<Shape>, Named {
        double area();
    }

    enum Kind {
        CIRCLE,
        SQUARE;

        Kind next() {
            return values()[0];
        }
    }

    record Point(double x, Registry owner) {
        double norm() {
            owner.reset();
            return square(x);
        }
    }

    static class Base {
        static class Inner {
            void ping() {
            }
        }

        void hello(String... names) {
        }
    }

    static class Child extends Base {
        @Override
        void hello(String... names) {
            super.hello(names);
            Inner inner = new Inner();
            inner.ping();
        }

        void each(java.util.List<Shape> shapes, Shape first) {
            shapes.forEach(s -> s.area());
            first.area();
            com.acme.more.Geometry.square(2);
            try {
                hello("a", "b");
            } catch (IllegalStateException error) {
                error.printStackTrace();
            }
            new Object() {
                void ignored() {
                    unknownHelper();
                }
            };
            Kind.CIRCLE.next();
            "text".trim();
        }
    }
}
