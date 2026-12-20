use std::fs;
use std::env;
use std::process::Command;
use std::fs::File;

mod http {
    pub fn get(url: &str) -> String { url.to_string() }
}

pub struct Svc { client: reqwest::Client }

impl Svc {
    pub fn fetch(&self, url: &str) {
        let body = reqwest::blocking::get(url);
        self.client.get(url);
        let local = http::get(url);
        self.missing.get(url).len();
    }
}

pub fn tools() {
    let out = Command::new("git").arg("status").output();
    let mut sh = Command::new("bash");
    sh.arg("-c");
    std::process::exit(0);
}

pub fn files(p: &str) {
    let s = fs::read_to_string(p);
    let f = File::create("x");
    std::fs::remove_file(p);
}

pub fn db() {
    let conn = rusqlite::Connection::open("x.db");
    let s3 = aws_sdk_s3::Client::new(&cfg);
}

pub fn envs() {
    let t = env::var("API_TOKEN");
    let a: Vec<String> = env::args().collect();
    let h = std::env::var_os("HOME");
}

mod reqwest_shim {
    pub fn get(url: &str) -> String { url.to_string() }
}

pub fn local_named_like_a_crate() {
    let a = reqwest_shim::get("x");
    let b = http::get("y");
}
