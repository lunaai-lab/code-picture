using Acme.Billing;
using static Acme.App.Util;
using Table = Acme.Tax.TaxTable;

namespace Acme.App
{
    public enum Mode
    {
        Fast,
        Slow,
    }

    public record Point(double X, Ledger Owner)
    {
        public void Touch() => Owner.Reconcile();
    }

    public struct Counter
    {
        public void Tick(params int[] steps)
        {
        }
    }

    public static class Program
    {
        public static void Main(string[] args)
        {
            var invoice = new Invoice(new List<Invoice.Line>());
            Account account = new Account();
            invoice.Pay(account);
            Shout("done");
            Util.Helper();
            new Table().Rate("EU");
            Find().Reconcile();
            Find()?.Go();
            args.ToString();
            new Counter().Tick(1, 2);
            Mode.Fast.ToString();
            Ledger.Make<int>();
            if (int.TryParse("1", out var n)) { }
            Mystery();
        }

        static Ledger Find() => new Ledger();
    }
}
