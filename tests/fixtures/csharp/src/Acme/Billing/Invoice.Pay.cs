namespace Acme.Billing;

public partial class Invoice
{
    public void Pay(Account account)
    {
        account.Debit(Total());
        Log("paid");
        this.Archive();
        base.Archive();
    }
}
