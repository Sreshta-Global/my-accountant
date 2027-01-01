"""A company's own payslip format: what the app can put in it, and what an employee's month gives. The Word file itself is handled in template.py."""

from datetime import date

from app.payroll import engine as g
from app.payroll import letters as L
from app.payroll.payslip import inr, words

EARN = {k: v[0] for k, v in g.PART_KINDS.items()} | {"overtime": "Overtime", "bonus": "Bonus or incentive", "arrears": "Arrears"}
CUT = {"pf": "PF", "esi": "ESI", "pt": "Professional tax", "lwf": "Labour welfare fund", "tds": "TDS", "loan": "Loan recovery"}
COMMON = {"company": "Name of the company", "company_address": "Address of the company", "logo": "Logo of the company", "pf_code": "PF code of the company", "esi_code": "ESI code of the company",
          "month": "Month and year", "month_from": "First day of the month", "month_to": "Last day of the month", "month_days": "Days in the month", "keep": "", "blank": ""}  # the same for everyone
OPTIONS = {k: v for k, v in COMMON.items() if v} | {
    "paid_days": "Days paid", "unpaid_days": "Unpaid days", "leave_taken": "Days of paid leave in the month", "leave_left": "Leave left, each type", "name": "Name of the employee", "code": "Employee number", "designation": "Post", "state": "State of work", "joined": "Joining date",
    "left": "Last working day", "dob": "Date of birth", "gender": "Gender", "pan": "PAN", "uan": "Universal Account Number (UAN)", "esi_no": "ESI number", "account": "Bank account number",
    "account_end": "Bank account, last 4 digits", "ifsc": "IFSC", "pay_table": "Table of earnings and deductions", "full": "Salary of a full month",
    **{f"e_{k}": f"Earning: {v}" for k, v in EARN.items()}, "other_earnings": "Earning: all those with no place of their own", "gross": "Total earnings",
    **{f"d_{k}": f"Deduction: {v}" for k, v in CUT.items()}, "other_deductions": "Deduction: all those with no place of their own", "deductions": "Total deductions",
    "net": "Net pay", "net_words": "Net pay, in words", "wages": "Wages for PF and ESI", "co_pf": "Company's share: PF", "co_esi": "Company's share: ESI", "co_lwf": "Company's share: labour welfare fund"}
SAME = {
    "company": "companyname employer employername organisation organization organisationname establishment establishmentname nameofestablishment nameoftheestablishment firmname",
    "company_address": "addressofcompany companyaddress officeaddress registeredoffice address", "logo": "companylogo", "pf_code": "pfcode pfestablishmentcode pfregistrationno", "esi_code": "esicode esiccode",
    "month": "monthyear payslipmonth salarymonth wageperiod payperiod period monthof formonth formonthof", "month_from": "periodfrom fromdate", "month_to": "periodto todate",
    "month_days": "daysinmonth totaldays calendardays noofdays monthdays", "paid_days": "dayspaid payabledays workeddays daysworked presentdays dayspresent paiddays attendance netpayabledays",
    "leave_left": "leavebalance balanceleave leavebalances leaveleft balanceofleave", "leave_taken": "leavetaken leaveavailed paidleave leavedays leaveswithpay leavewithpay",
    "unpaid_days": "lop lopdays lwp lwpdays lossofpay lossofpaydays absentdays daysabsent leavewithoutpay", "name": "employeename nameofemployee employee fullname nameoftheemployee",
    "code": "employeeid empid empcode employeecode employeeno empno", "designation": "position jobtitle role title", "state": "location worklocation", "joined": "doj dateofjoining joiningdate",
    "left": "dateofleaving dol lastworkingday", "dob": "birthdate", "gender": "sex", "pan": "panno pannumber", "uan": "uanno uannumber universalaccountnumber", "esi_no": "esino esicno esinumber esicnumber ipnumber",
    "account": "bankaccount accountno accountnumber bankaccountno bankaccountnumber bankacno acno", "ifsc": "ifsccode bankifsc",
    "pay_table": "salarytable earningsanddeductions earningstable paytable salarybreakup table", "full": "fixedsalary monthlysalary rateofwages wagerate ctc monthlygross",
    "e_basic": "basic basicpay basicsalary basicwages", "e_da": "da dearnessallowance", "e_special": "specialallowance splallowance", "e_other": "otherallowance otherallowances", "e_hra": "hra houserentallowance",
    "e_conveyance": "conveyance conveyanceallowance travelallowance transportallowance", "e_incentive": "incentive incentives", "e_expenses": "reimbursement reimbursements expenses", "e_overtime": "ot overtimewages overtimepay otwages",
    "e_bonus": "bonus", "e_arrears": "arrear arrears salaryarrears", "other_earnings": "otherearnings", "gross": "grosspay grosssalary grossearnings totalearnings grosswages totalearning",
    "d_pf": "pf epf providentfund employeepf pfdeduction employeespf pfcontribution", "d_esi": "esi esic employeeesi esideduction", "d_pt": "pt ptax proftax professionaltax", "d_lwf": "lwf welfarefund labourwelfarefund",
    "d_tds": "tds incometax it taxdeducted", "d_loan": "loan advance loanrecovery salaryadvance loanadvance advances", "other_deductions": "otherdeduction otherdeductions", "deductions": "totaldeduction totaldeductions",
    "net": "netsalary netpayable takehome takehomepay netamount netwages netpayment", "net_words": "netpayinwords amountinwords inwords netsalaryinwords rupeesinwords", "wages": "pfwages",
    "co_pf": "employerpf employerspf companypf employerpfcontribution", "co_esi": "employeresi employersesi companyesi", "co_lwf": "employerlwf companylwf",
}
LAW = (("company",), ("company_address",), ("name",), ("designation",), ("uan",), ("account", "account_end"), ("month", "month_from"), ("paid_days",), ("full",),
       ("e_basic", "pay_table"), ("gross", "pay_table"), ("deductions", "pay_table"), ("net",))  # Form V of the Central wage rules, 2026


def not_found(used: set[str]) -> list[str]:
    return [OPTIONS[k[0]] for k in LAW if not used & set(k)]


def _lines(r: dict) -> tuple[list, list]:
    """(key, name, amount) of what was earned and what was cut, without the nils."""
    earn = [(f"e_{'arrears' if x['name'] == 'Arrears' else x['kind']}", x["name"], x["amount"]) for x in r["earnings"] if x["amount"]]
    return earn, [(f"d_{k}", n, r[k]) for k, n in CUT.items() if r[k]]


def left_out(used: set[str], rows: list[dict]) -> dict[str, list[str]]:
    """Amounts this format would silently drop, so that its lines don't add up to the total: what, and whose."""
    out: dict[str, list[str]] = {}
    for r in rows:
        for side, rest in zip(_lines(r), ("other_earnings", "other_deductions")):
            itemised = any(k.startswith("e_" if rest == "other_earnings" else "d_") for k in used)
            if itemised and not used & {"pay_table", rest}:
                for k, n, _ in side:
                    if k not in used:
                        out.setdefault(n, []).append(r["person"]["name"])
    return out


def values(used: set[str], company: dict, month: date, r: dict) -> tuple[dict[str, str], list[list[str]]]:
    p, (earn, cut), (a, b) = r["person"], _lines(r), g.ends(month)
    acc = p.get("account") or ""
    v = {k: str(p.get(k) or "") for k in ("name", "code", "designation", "pan", "uan", "ifsc")} | {k: L._day(p.get(k)) for k in ("joined", "left", "dob")}
    v |= {"gender": {"F": "Female", "M": "Male", "O": "Other"}.get(p.get("gender") or "", ""), "esi_no": (p.get("esi_no") or "") if r["esi_covered"] else "", "account": acc, "account_end": acc[-4:], "state": r["state"]}
    v = {k: x or "-" for k, x in v.items()}
    v |= {"company": company["name"], "company_address": company.get("address") or "", "pf_code": company.get("pf_code") or "-", "esi_code": company.get("esi_code") or "-"}
    v |= {"month": f"{month:%B %Y}", "month_from": L._day(a.isoformat()), "month_to": L._day(b.isoformat()), "month_days": str(r["days"]), "paid_days": f"{r['paid_days']:g}", "unpaid_days": f"{r['off']:g}"}
    lv = r.get("leave") or {}
    v |= {"leave_taken": f"{lv.get('paid', 0) + lv.get('waived', 0):g}", "leave_left": ", ".join(f"{n} {d:g}" for n, d in lv.get("left", [])) or "-"}
    for lines, keys, rest in ((earn, [f"e_{k}" for k in EARN], "other_earnings"), (cut, [f"d_{k}" for k in CUT], "other_deductions")):
        v |= {k: inr(sum(x for k2, _, x in lines if k2 == k)) for k in keys}
        v[rest] = inr(sum(x for k, _, x in lines if k not in used))
    v |= {"full": inr(r["full"]), "gross": inr(r["gross"]), "deductions": inr(r["deductions"]), "net": inr(r["net"]), "net_words": f"Rupees {words(max(r['net'], 0))} only", "wages": inr(r["wages"]),
          "co_pf": inr(r["pf"]), "co_esi": inr(r["esi_co"]), "co_lwf": inr(r["lwf_co"])}
    cell = lambda x, i: [x[i][1], inr(x[i][2])] if i < len(x) else ["", ""]  # noqa: E731
    table = [["Earnings", "Rs.", "Deductions", "Rs."], *([*cell(earn, i), *cell(cut, i)] for i in range(max(len(earn), len(cut)))), ["Total", inr(r["gross"]), "Total", inr(r["deductions"])]]
    return v, table


def sample() -> dict:
    """A made-up employee, to see the format before any month is approved."""
    parts = [("basic", "Basic", 18000), ("hra", "House rent allowance", 7000), ("special", "Special allowance", 4000)]
    return {"person": {"name": "Sample Employee", "code": "000", "designation": "Accountant", "joined": "2025-06-01", "dob": "1995-05-14", "gender": "F", "pan": "ABCPX0000K", "uan": "100000000000", "account": "50100000000000", "ifsc": "HDFC0000000"},
            "earnings": [{"kind": k, "name": n, "amount": a} for k, n, a in parts], "gross": 29000, "full": 29000, "wages": 22000, "days": 31, "paid_days": 31, "off": 0, "esi_covered": False, "state": "Karnataka",
            "pf": 2640, "esi": 0, "pt": 200, "lwf": 0, "tds": 0, "loan": 0, "deductions": 2840, "net": 26160, "esi_co": 0, "lwf_co": 0, "leave": {"paid": 1, "waived": 0, "left": [["Casual and sick leave", 9], ["Earned leave", 12.5]]}}
