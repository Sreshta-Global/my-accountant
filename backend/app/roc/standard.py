"""The standard resolutions: who passes each, how, its words, what is typed into it, and what comes after it. A firm can change the words (RocRule "words").

In the words, {name} is filled from what is typed or from the company record. A part between << and >> is left out when nothing is typed for it.
The rules were read on professional websites, in ICSI papers and in copies of the Act on 2 January 2027."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

R, F = "RESOLVED THAT ", "\nRESOLVED FURTHER THAT "
WHO = {"board": "Board", "members": "Members", "preference": "Preference shareholders", "creditors": "Creditors", "debenture": "Debenture holders"}
GROUPS = {"start": "After incorporation", "bank": "Bank and money", "register": "Registrations", "run": "Running the company", "members": "Members", "class": "Preference shareholders, and other classes of shares", "creditors": "Creditors", "debenture": "Debenture holders"}


@dataclass(frozen=True)
class Ask:
    """One thing that is typed. kind: text | long | money | number | rate | date | person | signers | pick | cls."""
    key: str
    label: str
    kind: str = "text"
    default: str = ""  # may hold {names} of the company record
    options: tuple = ()
    need: bool = True
    hint: str = ""


@dataclass(frozen=True)
class Standard:
    key: str
    group: str
    who: str
    title: str
    text: str
    asks: tuple[Ask, ...] = ()
    how: tuple[str, ...] = ("meeting", "circulation")  # of the Board: also without a meeting. Of a class or creditors: meeting, consent
    kind: str = "ordinary"  # of the members
    need: str = ""  # of a class or creditors: special | consent34 | arrange | ninety | twothirds | each
    about: str = ""  # one line in the list
    after: tuple[tuple, ...] = ()  # (what, counted from: pass | inc | None, days)
    section: str = ""  # for Form MGT-14, where the resolution is filed
    effect: str = ""  # what goes into the company record: capital | office | auditor
    note: str = ""
    minutes: str = ""
    last: int | None = None  # days from incorporation within which it is passed
    look: tuple[str, ...] = ()  # things to look at


ALL: dict[str, Standard] = {}


def _add(*a, **k) -> None:
    s = Standard(*a, **k)
    ALL[s.key] = s


WHOM = Ask("who", "Authorised person or persons", "signers")
OK = "{who} {who_is}"
BANK, NO = Ask("bank", "Bank and branch", hint="Sample Bank, Jayanagar Branch, Bengaluru"), Ask("no", "Account number")
FIRM, FRN = Ask("firm", "Name of the audit firm"), Ask("frn", "Firm registration number", hint="000000S")
STATE = Ask("state", "State", default="Karnataka")
PASS = lambda what, days=None: (what, "pass", days)  # noqa: E731
COPY = PASS("Give the certified copy to the bank")
ONLY = ("meeting",)

# ---- the Board, after incorporation
_add("certificate", "start", "board", "Certificate of Incorporation", R + "the Certificate of Incorporation of the Company dated {incorporated}, issued by the Registrar of Companies, with CIN {cin}, and the memorandum and articles of association as registered, are noted and taken on record.", about="With the memorandum and the articles", note="To note the certificate, the memorandum and the articles.", minutes="The Certificate of Incorporation dated {incorporated}, the PAN and the TAN of the Company, and a copy of its memorandum and articles of association were placed before the Board.", last=30)
_add("first_directors", "start", "board", "First Directors", R + "{directors}, named as the first Directors at incorporation, are noted as Directors of the Company from {incorporated}.", about="Those named at incorporation", note="To note the Directors named at incorporation.", last=30)
_add("interest_first", "start", "board", "Interest of the Directors, and Form DIR-8", R + "the disclosures of interest in Form MBP-1 and the declarations in Form DIR-8 received from the Directors are noted and taken on record.", how=ONLY, about="Forms MBP-1 and DIR-8 of every Director", note="To note Forms MBP-1 and DIR-8 of every Director.", minutes="Form MBP-1 under section 184(1) and Form DIR-8 under section 164(2) of the Companies Act, 2013, received from all the Directors, were read and noted.", last=30)
_add("office_first", "start", "board", "Registered office", R + "the registered office of the Company is at {office}, and its books of account, registers and minutes are kept there.", about="Its address, and where the books are kept", note="To note the address of the registered office.", minutes="The Board noted that the address given at incorporation is the registered office, and that the name board and the letterheads have to show what section 12(3) of the Companies Act, 2013 asks for.", last=30)
_add("auditors_first", "start", "board", "First Auditors", R + "under section 139(6) of the Companies Act, 2013, {firm}, Chartered Accountants (firm registration no. {frn}), are appointed as the first Auditors of the Company, to hold office until the conclusion of the first Annual General Meeting, at a remuneration to be agreed between the Board and the Auditors." + F + OK + " to inform the Auditors and to file Form ADT-1.", (FIRM, FRN, WHOM), about="Within 30 days, then ADT-1", note="To appoint the first Auditors within 30 days of incorporation, section 139(6).", minutes="The written consent and the certificate of eligibility of {firm}, Chartered Accountants, were placed before the Board.", effect="auditor", last=30, look=("Get the written consent and the certificate of the Auditors before the meeting", "If the Board does not do it in 30 days, the members appoint them within 90 days"))
_add("bank_first", "start", "board", "Bank account", "", about="", last=30)  # the words of bank_open, put in below
_add("certificates", "start", "board", "Money of the subscribers, and share certificates", R + "the subscription of the following to the memorandum is noted: {subscribers}." + F + "after the money is received in the bank account of the Company, share certificates in Form SH-1 are issued to them, signed by {sign}, and the stamp duty on the certificates is paid.", (Ask("sign", "Certificates signed by", "signers"),), how=ONLY, about="Within 2 months", note="To note the money to be received from the subscribers and to issue their certificates.", minutes="The Board noted that the certificates have to be given within two months of incorporation under section 56(4)(a) of the Companies Act, 2013.", after=(("Give the share certificates", "inc", 60),), last=60)
_add("inc20a", "start", "board", "Declaration to begin business", R + OK + " to sign and file the declaration in Form INC-20A with the Registrar of Companies, with the bank statement that shows the money received from the subscribers.", (WHOM,), about="INC-20A, within 180 days", note="To authorise Form INC-20A.", minutes="The Board noted that the Company cannot begin business or borrow until the declaration under section 10A of the Companies Act, 2013 is filed, within 180 days of incorporation, after every subscriber has paid for the shares.", after=(("File Form INC-20A", "inc", 180),))
_add("first_year", "start", "board", "First financial year", R + "the first financial year of the Company is from {incorporated} to {first_end}, and every later year is from 1 April to 31 March.", about="When the first books close", note="To note the first financial year.", last=30)
_add("expenses", "start", "board", "Expenses before incorporation", R + "the expenses of {amount} paid by {payer} to form the Company are approved and repaid after the Company begins business.", (Ask("amount", "Amount ₹", "money"), Ask("payer", "Paid by")), about="Approve and repay them", note="To approve what was spent to form the Company.", minutes="A list of the expenses paid to form the Company, with bills, was placed before the Board.")
_add("registrations", "start", "board", "Registrations", R + OK + " to apply for registration of the Company under the goods and services tax laws, as a micro or small enterprise (Udyam), for professional tax and under the shops and establishments law of {state}, to sign the forms, give the papers, and act for the Company before the officers.", (WHOM, STATE), about="GST, Udyam, professional tax and Shops, in one", note="GST, MSME (Udyam), professional tax and Shops and Establishments.")
_add("authority", "start", "board", "Authority to sign for the Company", R + OK + " to sign contracts in the ordinary course of business, and returns and forms under the tax, labour and company laws, for the Company.", (WHOM,), about="Contracts, tax and other forms", note="To name who signs contracts, and tax and other forms.")

# ---- bank and money
_add("bank_open", "bank", "board", "Open a bank account", R + "a {kind} account in the name of the Company is opened with {bank}." + F + "{who} {who_are} {mode} to sign the forms for opening the account, and to operate it by cheque, internet banking or otherwise<<, {each}up to {limit} for one payment{above}>>." + F + "the bank may act on this resolution until it receives in writing a copy of a later resolution that changes it.",
     (BANK, Ask("kind", "Kind of account", "pick", "current", ("current", "savings", "cash credit", "overdraft", "fixed deposit", "escrow")), Ask("who", "Who can sign", "signers"), Ask("mode", "How they sign", "pick", "severally", ("severally", "jointly")), Ask("limit", "Limit for one payment ₹", "money", need=False, hint="Empty is no limit")), about="Current account, who signs, limits", note="To open a bank account.", after=(COPY,), look=("Ask the bank if it wants its own wording. Paste it here and it is used in place of this",))
ALL["bank_first"] = replace(ALL["bank_open"], key="bank_first", group="start", title="Bank account", last=None)
_add("bank_sign", "bank", "board", "Change who signs at the bank", R + "from {from}, the authority of {old} to operate account no. {no} with {bank} ends, and {who} {who_are} {mode} to operate it in that place.", (BANK, NO, Ask("from", "From", "date"), Ask("old", "Whose authority ends"), Ask("who", "Who signs now", "signers"), Ask("mode", "How they sign", "pick", "severally", ("severally", "jointly"))), about="One goes, another comes", after=(COPY,))
_add("bank_close", "bank", "board", "Close a bank account", R + "account no. {no} with {bank} is closed and its balance is sent to account no. {to_no} with {to_bank}." + F + OK + " to sign the letter and to give back the cheque books and cards.", (BANK, NO, Ask("to_bank", "Balance goes to the bank"), Ask("to_no", "Account number there"), WHOM), about="And where the balance goes", after=(COPY,))
_add("bank_net", "bank", "board", "Internet banking and cards", R + "the Company uses internet banking, mobile banking and cards on account no. {no} with {bank}, with {maker} to enter and {checker} to approve payments up to {limit} a day.", (BANK, NO, Ask("maker", "Who enters payments"), Ask("checker", "Who approves them"), Ask("limit", "Limit for a day ₹", "money")), about="Who enters and who approves payments", after=(COPY,))
_add("loan_bank", "bank", "board", "Loan from a bank", R + "under section 179(3)(d) of the Companies Act, 2013, the Company borrows up to {amount} from {bank} on the terms of the sanction letter dated {letter}<<, with a charge on {assets}>>." + F + OK + " to sign the loan papers and the forms for the charge.", (BANK, Ask("amount", "Amount ₹", "money"), Ask("letter", "Sanction letter dated", "date"), Ask("assets", "Charge on", need=False, hint="stock and book debts"), WHOM), how=ONLY, about="At a meeting only", after=(COPY, ("If there is a charge, record it in the company record. Form CHG-1 is then shown there", "pass", 30)))
_add("loan_director", "bank", "board", "Loan from a Director", R + "the Company accepts a loan of up to {amount} from {lender}, Director, at {rate} a year, repayable {terms}, on the written declaration that the money is not given out of borrowed funds.", (Ask("lender", "Director who lends", "person"), Ask("amount", "Amount ₹", "money"), Ask("rate", "Interest, 0 for none", "rate"), Ask("terms", "Repayable", hint="on demand")), how=ONLY, about="With the declaration", after=(PASS("Keep the declaration that the money is not borrowed"), ("Show the loan in Form DPT-3 by 30 June each year", None, None)))
_add("loan_give", "bank", "board", "Loan, guarantee or investment by the Company", R + "under sections 179(3) and 186 of the Companies Act, 2013, the Company {what} {party} up to {amount}<< at {rate} a year>>, for {purpose}.", (Ask("what", "What the Company does", "pick", "lends to", ("lends to", "gives a guarantee for", "invests in")), Ask("party", "To or for whom"), Ask("amount", "Amount ₹", "money"), Ask("rate", "Interest", "rate", need=False), Ask("purpose", "For what")), how=ONLY, about="All Directors present have to agree", after=(PASS("Record it in the company record, so that it comes into the register MBP-2"),), look=("Every Director present at the meeting has to agree, section 186(5)", "Above 60% of capital and free reserves, or 100% of free reserves, the members have to pass a special resolution first", "Not to a Director or a firm of a Director, section 185, unless the conditions for private companies are met"))

# ---- registrations
_add("gst", "register", "board", "GST registration", R + OK + " to apply for registration of the Company under the goods and services tax laws in {state}, to sign as authorised signatory with digital signature or by code, and to act for the Company before the officers.", (WHOM, STATE), about="Authorised signatory")
_add("pf_esi", "register", "board", "Provident fund and ESI", R + OK + " to apply for the codes of the Company under the provident fund and employees’ state insurance laws, and to sign the returns.", (WHOM,), about="Codes and returns")
_add("pt_shops", "register", "board", "Professional tax, and Shops and Establishments", R + OK + " to apply for registration under the professional tax law and the shops and establishments law of {state}, and to sign the returns.", (WHOM, STATE), about="By State")
_add("msme", "register", "board", "MSME (Udyam)", R + OK + " to register the Company on the Udyam portal as a {size} enterprise.", (WHOM, Ask("size", "Size", "pick", "micro", ("micro", "small", "medium"))), about="Micro, small or medium")
_add("iec", "register", "board", "Import Export Code", R + OK + " to apply to the Directorate General of Foreign Trade for an Importer Exporter Code for the Company, and to change it when needed.", (WHOM,), about="From the DGFT")
_add("trademark", "register", "board", "Trademark", R + "the Company applies to register the trademark {mark} in class {class}, and {agent} is appointed as its agent for this." + F + OK + " to sign the forms.", (Ask("mark", "The mark"), Ask("class", "Class"), Ask("agent", "Agent or attorney"), WHOM), about="With an agent")
_add("licence", "register", "board", "Startup India, food licence, trade licence and others", R + OK + " to apply to {office_of} for {licence}, and to sign the forms and give the papers.", (WHOM, Ask("licence", "Registration or licence", hint="a food licence"), Ask("office_of", "From which office", hint="the Food Safety and Standards Authority of India")), about="Any other registration")
_add("tax_portal", "register", "board", "Income tax portal and digital signature", R + OK + " to register the digital signature and to sign the returns and replies of the Company on the income tax and TDS portals.", (WHOM,), about="Income tax and TDS")

# ---- running the company
_add("rent", "run", "board", "Rent a place, or open a branch", R + "the Company takes on rent {place} from {from} for {period} at {rent} a month<<, with a deposit of {deposit}>>, on the terms of the draft agreement placed before the Board." + F + OK + " to sign the agreement and to do all that is needed for this.", (Ask("place", "Address"), Ask("from", "From", "date"), Ask("period", "For how long", hint="11 months"), Ask("rent", "Rent a month ₹", "money"), Ask("deposit", "Deposit ₹", "money", need=False), WHOM), about="Shop, office or godown", after=(PASS("Add the new place to the GST and Shops registrations"),))
_add("office_same", "run", "board", "Registered office in the same city", R + "under section 12 of the Companies Act, 2013, the registered office of the Company is moved from {office} to {address}, in the same city, from {from}." + F + OK + " to sign and file Form INC-22 with the Registrar of Companies.", (Ask("address", "New address", "long"), Ask("from", "From", "date"), WHOM), how=ONLY, about="INC-22, 30 days", effect="office", look=("Only inside the same city, town or village. Outside it the members pass a special resolution",), after=(PASS("Change the address on the name board, letterheads, GST, PAN and bank"),))
_add("contract", "run", "board", "Authority to sign contracts, or for a tender", R + OK + " to sign {what} with {party} for {subject}<< up to {amount}>>, and to do all that is needed for this.", (WHOM, Ask("what", "What is signed", "pick", "the contract", ("the contract", "the tender")), Ask("party", "With whom"), Ask("subject", "For what"), Ask("amount", "Up to ₹", "money", need=False)), about="One contract or tender")
_add("call_interest", "run", "board", "Interest on a late call given up", R + "under {article} of the Company, the interest of {amount} payable by {member} on the call paid late is waived.", (Ask("member", "Member", "person"), Ask("amount", "Interest ₹", "money"), Ask("article", "Article that allows it", default="article 16 of the articles of association")), about="For a call on shares that was paid late")
_add("case", "run", "board", "Case in a court or a tax office", R + OK + " to file, defend and settle {case} before {court}, to sign the papers and to appoint advocates.", (WHOM, Ask("case", "The case"), Ask("court", "Court or officer")), about="File, defend, appoint advocates")
_add("related", "run", "board", "Contract with a related party", R + "under section 188 of the Companies Act, 2013, the Company enters into {what} with {party}, in which {director} is interested as {relation}, for {amount} a year from {from}, in the ordinary course of business and on terms at arm’s length.", (Ask("what", "The contract", hint="a contract to buy packing material"), Ask("party", "With whom"), Ask("director", "Director who is interested", "person"), Ask("relation", "As what", hint="partner"), Ask("amount", "Amount a year ₹", "money"), Ask("from", "From", "date")), how=ONLY, about="A Director is interested", after=(PASS("Record it in the company record, so that it comes into the register MBP-4"),), look=("Above the limits of rule 15 (10% of turnover or net worth, as the case is) the members have to approve first, unless it is in the ordinary course and at arm’s length",))

# ---- the members
_add("auditors_members", "members", "members", "First Auditors, when the Board did not appoint them", R + "under section 139(6) of the Companies Act, 2013, {firm}, Chartered Accountants (firm registration no. {frn}), are appointed as the first Auditors of the Company until the conclusion of the first Annual General Meeting, at a remuneration to be agreed between the Board and the Auditors.", (FIRM, FRN), about="Within 90 days", effect="auditor", last=120)
_add("capital", "members", "members", "Increase the authorised capital", R + "under sections 13, 61 and 64 of the Companies Act, 2013, and {article} of the Company, the authorised share capital of the Company is increased from {old_capital} to {new_capital}." + F + "clause V of the memorandum of association is changed to read that the authorised share capital of the Company is {new_capital}." + F + OK + " to file Form SH-7 with the Registrar of Companies within 30 days.", (Ask("cls", "Class of shares", "cls"), Ask("shares", "New number of shares in all", "number"), Ask("article", "Article that allows it", default="the articles of association"), WHOM), about="Ordinary resolution, SH-7", effect="capital", look=("Ordinary resolution if the articles allow an increase. If not, change the articles at the same meeting, by special resolution", "Stamp duty and the fee to the Registrar depend on the new capital and the State"), after=(PASS("Change clause V in every copy of the memorandum"),))
_add("name", "members", "members", "Change the name", R + "under section 13 of the Companies Act, 2013, and subject to the approval of the Central Government, the name of the Company is changed from {company} to {new}, in clause I of the memorandum and wherever it is found in the articles." + F + OK + " to file Forms MGT-14 and INC-24 with the Registrar of Companies.", (Ask("new", "New name"), WHOM), kind="special", section="13, change of name", about="Special resolution, MGT-14, INC-24", look=("Reserve the new name on the MCA site first",), after=(PASS("File Form INC-24"), PASS("Change the name on the board, letterheads, bank, PAN and GST after the new certificate comes")))
_add("objects", "members", "members", "Change the objects", R + "under section 13 of the Companies Act, 2013, clause III(a) of the memorandum of association is changed by {how_} the following: {objects}." + F + OK + " to file Form MGT-14 with the Registrar of Companies.", (Ask("how_", "Change", "pick", "adding", ("adding", "putting in place of the present objects")), Ask("objects", "New objects", "long"), WHOM), kind="special", section="13, change of the objects", about="Special resolution, MGT-14")
_add("articles", "members", "members", "Change the articles", R + "under section 14 of the Companies Act, 2013, {change}." + F + OK + " to file Form MGT-14, with the explanatory statement and the changed articles, with the Registrar of Companies within 30 days.", (Ask("change", "The change", "long", default="the set of articles of association placed before this meeting and signed by the Chairperson is adopted in place of the present articles of the Company"), WHOM), kind="special", section="14, change of the articles of association", about="Special resolution, MGT-14", after=(PASS("Put the new articles in every copy, section 15"),))
_add("office_out", "members", "members", "Registered office outside the city, same State", R + "under section 12(5) of the Companies Act, 2013, the registered office of the Company is moved from {office} to {address}, in the State of {state}, from {from}." + F + OK + " to file Forms MGT-14 and INC-22 with the Registrar of Companies.", (Ask("address", "New address", "long"), STATE, Ask("from", "From", "date"), WHOM), kind="special", section="12(5), registered office outside the city", about="Special resolution, MGT-14, INC-22", effect="office", look=("If the office goes under another Registrar in the same State, the Regional Director has to confirm it first",))
_add("loans_above", "members", "members", "Loans and investments above the limit", R + "under section 186(3) of the Companies Act, 2013, the Board is authorised to give loans and guarantees and to make investments up to {amount} in all, even above the limit of section 186(2).", (Ask("amount", "Up to ₹ in all", "money"),), kind="special", section="186(3), loans and investments above the limit", about="Special resolution, MGT-14")
_add("related_members", "members", "members", "Contract with a related party above the limit", R + "under section 188 of the Companies Act, 2013, the contract with {party}, {relation}, for {subject} up to {amount} a year from {from} is approved.", (Ask("party", "With whom"), Ask("relation", "Relation", hint="a firm of which a Director is a partner"), Ask("subject", "For what"), Ask("amount", "Amount a year ₹", "money"), Ask("from", "From", "date")), about="Section 188")
_add("bonus", "members", "members", "Bonus shares", R + "under section 63 of the Companies Act, 2013, {amount} out of {source} is used to issue {shares} fully paid bonus shares of {face} each, {one} for every {many} held on {held}.", (Ask("amount", "Amount used ₹", "money"), Ask("source", "Out of", default="the free reserves"), Ask("shares", "Bonus shares in all", "number"), Ask("face", "Face value ₹", "money"), Ask("one", "New shares", default="one"), Ask("many", "For every", hint="two"), Ask("held", "Held on", "date")), about="Ordinary resolution, PAS-3 later", after=(PASS("Allot the shares at a Board meeting and record the allotment. Form PAS-3 is then shown in the company record"),), look=("The articles have to allow it, and the Board recommends it first",))
_add("auditors_remove", "members", "members", "Remove the Auditors before their time", R + "under section 140(1) of the Companies Act, 2013, and after the approval of the Central Government by its order dated {order}, {firm} are removed from the office of Auditors of the Company.", (FIRM, Ask("order", "Order dated", "date")), kind="special", section="140(1), removal of the Auditors", about="Special resolution, after ADT-2", look=("Form ADT-2 goes to the Regional Director within 30 days of a Board resolution. The members meet within 60 days of the approval", "The Auditors have to be heard"))

# ---- classes of shares
_add("class_rights", "class", "preference", "Change the rights of the class", R + "under section 48 of the Companies Act, 2013, and {article} of the Company, the holders of the {cls_shares} {cls} shares of {cls_face} each consent to the following change in their rights from {from}: {change}. All their other rights stay as they are.", (Ask("article", "Article that allows it", default="the articles of association"), Ask("change", "The change", "long", hint="the rate of the fixed dividend goes from 9% to 8% a year"), Ask("from", "From", "date")), how=("meeting", "consent"), need="special", section="48, change in the rights of a class of shares", about="Their own meeting, or three fourths in writing", look=("If the change touches another class of shares, that class has to agree too", "Holders of 10% who did not agree can go to the Tribunal within 21 days"))
_add("class_new", "class", "preference", "New preference shares in place of redemption", R + "under section 55(3) of the Companies Act, 2013, the holders of the {cls} shares consent to the issue of {shares} redeemable preference shares of {face} each for the amount due to them, including the dividend, subject to the approval of the Tribunal.", (Ask("shares", "New shares", "number"), Ask("face", "Face value ₹", "money")), how=("consent",), need="consent34", about="Three fourths in value, and the Tribunal", after=(PASS("Apply to the Tribunal for its approval"),))
_add("class_convert", "class", "preference", "Convert preference shares into equity shares", R + "the holders of the {cls} shares consent to the conversion of {old} of them into {shares} equity shares of {face} each from {from}, ranking equally with the present equity shares.", (Ask("old", "Shares converted", "number"), Ask("shares", "Equity shares they become", "number"), Ask("face", "Face value ₹", "money"), Ask("from", "From", "date")), how=("meeting", "consent"), need="special", section="48, conversion of a class of shares", about="As the terms say, or by section 48", look=("Look at the terms of issue. If they already give the conversion, the consent of the class is not needed",), after=(PASS("Allot the equity shares and record the allotment. Form PAS-3 is then shown in the company record"),))

# ---- creditors
OWED = Ask("as_on", "Amounts due on", "date")
_add("time", "creditors", "creditors", "More time to pay", R + "the creditors of the Company listed in the annexure to the notice, to whom the Company owes {total} on {as_on}, agree that the money due to them is paid in {number} equal monthly instalments from {from}<<, without interest up to {free}>>." + F + "if an instalment is late by more than 15 days, the full balance due to that creditor becomes payable at once.", (OWED, Ask("number", "Monthly instalments", "number"), Ask("from", "First one on", "date"), Ask("free", "No interest up to", "date", need=False)), how=("meeting", "consent"), need="each", about="Binds only the creditors who sign", look=("This binds only the creditors who agree. To bind all of them, the Tribunal has to call the meeting and approve", "The Board approves the proposal first"))
_add("arrange", "creditors", "creditors", "Arrangement with the creditors", R + "the scheme of arrangement between {company} and its {kind} creditors dated {scheme}, placed before this meeting, is approved, with the changes the Tribunal may make.", (OWED, Ask("kind", "Which creditors", "pick", "unsecured", ("unsecured", "secured")), Ask("scheme", "Scheme dated", "date")), how=("meeting",), need="arrange", about="Meeting called by the Tribunal", after=(PASS("Report the result to the Tribunal"), ("File the order with the Registrar within 30 days of getting it", None, None)), look=("The Tribunal calls this meeting under section 230 and names its Chairperson. Keep its order", "A majority in number, with three fourths in value of those who vote, has to agree. Then the Tribunal approves"))
_add("no_meeting", "creditors", "creditors", "Consent without a meeting", R + "the creditors who sign, to whom the Company owes the amounts shown on {as_on}, agree to the scheme of arrangement dated {scheme} and that the Tribunal does without a meeting of the creditors.", (OWED, Ask("scheme", "Scheme dated", "date")), how=("consent",), need="ninety", about="Nine tenths in value, by affidavit", look=("Each creditor gives it as an affidavit, section 230(9)",), after=(PASS("Give the affidavits to the Tribunal"),))
_add("liquidate", "creditors", "creditors", "Voluntary liquidation", R + "the special resolution of the members dated {members_on} to liquidate the Company voluntarily, and to appoint {liquidator}, insolvency professional (registration no. {reg}), as liquidator, is approved.", (OWED, Ask("members_on", "Members’ special resolution of", "date"), Ask("liquidator", "Insolvency professional"), Ask("reg", "Registration number")), how=("meeting", "consent"), need="twothirds", about="Two thirds in value, within 7 days of the members", look=("Within 7 days of the special resolution of the members, section 59 of the Insolvency and Bankruptcy Code, 2016. The insolvency professional leads this work, and checks the rules that apply on the day", ), after=(PASS("Tell the Registrar and the Insolvency Board within 7 days", 7),))
_add("no_objection", "creditors", "creditors", "No objection", R + "the creditors who sign, to whom the Company owes the amounts shown on {as_on}, have no objection to {what}.", (OWED, Ask("what", "What the Company proposes", hint="the removal of the name of the Company from the register")), how=("consent",), need="each", about="For strike off, another State, or a reduction of capital")

# ---- debenture holders
_add("deb_terms", "debenture", "debenture", "Change the terms of the debentures", R + "the holders of the {name} agree to change {term} from {present} to {new} from {from}.", (Ask("name", "The debentures", hint="12% secured debentures"), Ask("term", "What changes", hint="the date of redemption"), Ask("present", "From the present"), Ask("new", "To the new"), Ask("from", "From", "date")), how=("meeting", "consent"), need="consent34", about="As the trust deed says", look=("The debenture trust deed says who has to agree. It is often three fourths in value",), after=(PASS("If the charge changes, record it in the company record. Form CHG-1 is then shown there", 30),))
_add("deb_trustee", "debenture", "debenture", "Remove the trustee", R + "{old} is removed from the office of trustee for the holders of the {name}, and {new} is appointed in that place.", (Ask("name", "The debentures", hint="12% secured debentures"), Ask("old", "Trustee who goes"), Ask("new", "New trustee")), how=("meeting", "consent"), need="consent34", about="Three fourths in value, rule 18(2)")

OWN = {w: Standard("own", "", w, "", "", how=("meeting", "circulation") if w == "board" else ("meeting",) if w == "members" else ("meeting", "consent"), need="" if w in ("board", "members") else "special" if w == "preference" else "consent34" if w == "debenture" else "each", section="[the section]" if w in ("members", "preference") else "") for w in WHO}
FIRST = ("certificate", "first_directors", "interest_first", "office_first", "auditors_first", "bank_first", "certificates", "inc20a", "first_year", "expenses", "registrations", "authority")
LINKS = [("Appointment of a Director", "In Compliances", "/roc/compliances?work=appoint", ("board", "members")), ("A Director leaves", "In Compliances", "/roc/compliances?work=leave", ("board", "members")), ("Share transfer", "In Compliances", "/roc/compliances?work=transfer", ("board",)), ("Accounts, Board’s Report and AGM", "In Annual filing", "/roc/compliances", ("board", "members"))]
AUTO = {"company": "name of the Company", "cin": "CIN", "incorporated": "date of incorporation", "office": "registered office", "directors": "names of the Directors", "first_end": "end of the first year", "subscribers": "the first shareholders with their shares", "old_capital": "present authorised capital", "new_capital": "new authorised capital", "total": "total due to the creditors", "cls": "class of shares", "cls_shares": "number of shares of the class", "cls_face": "face value of the class"}
SLOT = re.compile(r"\{([a-z_0-9]+)\}")


def names_in(text: str) -> set[str]:
    return set(SLOT.findall(text))


def known(s: Standard) -> set[str]:
    """What the words of this one may ask for."""
    out = {a.key for a in s.asks} | set(AUTO)
    for a in s.asks:
        if a.kind == "signers":
            out |= {f"{a.key}_is", f"{a.key}_are"}
    return out | {"each", "above"}


def of(key: str, who: str, firm: dict) -> Standard | None:
    """The standard resolution with the firm's own words, where it has any. firm: {key: {title, text, note, minutes}}."""
    s = OWN[who] if key == "own" else ALL.get(key)
    if s is None or s.who != who:
        return None
    mine = {k: v for k, v in (firm.get(key) or {}).items() if k in ("title", "text", "note", "minutes") and isinstance(v, str)}
    return replace(s, **mine) if mine else s


def fill(text: str, vals: dict[str, str], lack) -> str:
    """Puts the values in. lack(name) gives the [mark] for one that is missing."""
    def part(m: re.Match) -> str:
        return m[1] if all(vals.get(n) for n in names_in(m[1]) - {"each", "above"}) else ""

    text = re.sub(r"<<(.*?)>>", part, text, flags=re.S)
    text = SLOT.sub(lambda m: vals[m[1]] if vals.get(m[1]) is not None and (vals[m[1]] or m[1] in ("mode", "each", "above")) else lack(m[1]), text)
    return re.sub(r" +([,.;:])", r"\1", re.sub(r"[ \t]{2,}", " ", text))
