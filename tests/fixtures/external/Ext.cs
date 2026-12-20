using System;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using Microsoft.Data.Sqlite;
using static System.IO.File;

namespace Acme.Ext
{
    public class Ext
    {
        private readonly HttpClient _http = new HttpClient();

        public string Fetch(string url)
        {
            var msg = new HttpRequestMessage();
            return _http.GetStringAsync(url).Result;
        }

        public void Tools()
        {
            Process.Start("git", "status");
            var psi = new ProcessStartInfo { FileName = "cmd.exe", Arguments = "/c dir" };
        }

        public void Files(string p)
        {
            var s = File.ReadAllText(p);
            var t = ReadAllLines(p);
            Directory.CreateDirectory(p);
            var name = Path.GetFileName(p);
            using var w = new StreamWriter(p);
        }

        public void Db()
        {
            using var c = new SqliteConnection("Data Source=x");
            c.Open();
        }

        public string Env() => Environment.GetEnvironmentVariable("API_TOKEN");
    }
}

namespace Acme.Other
{
    class HttpClient { public void GetStringAsync(string u) { } }
    class User
    {
        void Go() { var h = new HttpClient(); h.GetStringAsync("x"); System.IO.File.Delete("y"); }
    }
}
