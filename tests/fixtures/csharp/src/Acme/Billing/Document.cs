namespace Acme.Billing
{
    public abstract class Document
    {
        private readonly string _kind;

        protected Document(string kind)
        {
            _kind = kind;
        }

        protected void Log(string message)
        {
            Console.WriteLine(_kind + message);
        }

        protected virtual void Archive()
        {
            Archiver.Store(this);
        }

        protected double Round(double value) => Math.Round(value);
    }

    public interface IPayable
    {
        void Pay(Account account);
    }

    internal static class Archiver
    {
        public static void Store(Document document)
        {
        }
    }

    public class Account
    {
        public string Owner { get; set; } = Names.Default();

        public void Debit(double amount)
        {
            Audit(amount);
        }

        private void Audit(double amount)
        {
            var text = amount.ToString();
            text.Trim();
        }
    }
}
