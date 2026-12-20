package com.acme.ext;

import java.io.FileWriter;
import java.io.File;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.nio.file.*;
import java.sql.Connection;
import java.sql.DriverManager;
import static java.lang.System.getenv;

class HttpClientLocal { void send() { } }

public class Ext {
    private final HttpClient http = HttpClient.newHttpClient();
    private Connection conn;

    String fetch(HttpRequest request) throws Exception {
        HttpRequest r = HttpRequest.newBuilder().build();
        local();
        return this.http.send(request, null).body();
    }

    void tools() throws Exception {
        new ProcessBuilder("git", "status").start();
        new ProcessBuilder("bash", "-c", "ls").start();
        Runtime.getRuntime().exec("deploy.sh");
    }

    void files(Path p) throws Exception {
        String s = Files.readString(p);
        new FileWriter("out.txt").close();
        File f = new File("x");
        f.delete();
        Path q = Paths.get("y");
    }

    void db() throws Exception {
        Connection c = DriverManager.getConnection("jdbc:x");
        conn.prepareStatement("select 1");
        c.close();
    }

    void env() {
        String a = System.getenv("API_TOKEN");
        String b = getenv("HOME");
        String[] args = new String[0];
    }

    void local() {
        new HttpClientLocal().send();
    }
}

class Static {
    void more() throws Exception {
        java.nio.file.Files.delete(null);
        Runtime.getRuntime().exec(new String[] {"/usr/bin/docker", "ps"});
    }
}
