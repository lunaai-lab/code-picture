using System;
using System.Collections.Generic;
using Acme.Tax;

namespace Acme.Billing;

public partial class Invoice : Document, IPayable
{
    private readonly TaxTable _table = new TaxTable();
    private List<Line> _lines;

    public Invoice(List<Line> lines) : base("invoice")
    {
        _lines = lines;
    }

    public double Total()
    {
        double sum = 0;
        foreach (Line line in _lines)
        {
            sum += line.Amount();
        }
        return sum * _table.Rate("EU") + Round(sum);
    }

    public double Total(int discount) => Total() - discount;

    public class Line
    {
        public double Amount() => 1.0;
    }
}
