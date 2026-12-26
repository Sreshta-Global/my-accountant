My Accountant - Tally connector
================================

What it does
  Lets My Accountant read from Tally (Tally.ERP 9 or any TallyPrime release) on your office PC or server.
  It only calls out to __SERVER_URL__ over HTTPS. Nothing on your network is opened to the internet,
  and Tally never goes online. By default it reads only: the connector itself refuses any request that
  would write into Tally (it passes on only Tally "Export" requests). It runs in the background
  under Windows' low-privilege LOCAL SERVICE account.

Posting into Tally (optional)
  To let My Accountant post the bills you approve as vouchers, run install.cmd again and answer Y to
  "Allow posting into Tally?" (press Enter at the key question to keep the installed key), or run
  powershell -ExecutionPolicy Bypass -File .\install.ps1 -AllowWrites
  Run install.cmd again and answer N to make it read only again.
  Try the first posts on a copy of the company (Tally: back up and restore under another name).

Password-protected companies (one connector per staff PC)
  Tally asks for a company's password only when it is loaded; after that it answers anyone who reaches
  its port. So don't load protected companies on a shared PC. Install a connector on each staff PC
  that opens them (Connect > Tally > Add another PC gives each PC its own key). The staff member opens
  the company in Tally on their own PC with its password as usual; My Accountant sends that company's
  work only to a PC where it is open right now, and otherwise it waits. No password ever reaches
  My Accountant or the connector. Answer Y to "Close Tally's port to other PCs?" so other office PCs
  can't read what is open in Tally there.

Before you start (in Tally)
  1. Open Tally and load the companies you want to connect.
  2. TallyPrime: F1 (Help) > Settings > Connectivity > Client/Server configuration:
       "TallyPrime acts as" = Both (or Server), Port = 9000.
     Tally.ERP 9: F12 Configure > Advanced Configuration: "Tally.ERP 9 is acting as" = Both, Port = 9000.
  3. Keep Tally open with those companies loaded while My Accountant reads from it.

Install (once, on the PC that runs Tally or any PC on the same network)
  1. Unzip this folder, e.g. to the Desktop.
  Easiest: double-click install.cmd, click Yes when Windows asks for administrator rights, paste the
  connector key (right-click), press Enter, and press Enter again if Tally runs on the same PC.
  The window stays open at the end so you can read the result.
  Or by hand:
  2. Start "Windows PowerShell" as Administrator (right-click > Run as administrator).
  3. Go to the folder:   cd "$env:USERPROFILE\Desktop\MyAccountantTallyConnector"
  4. Run, pasting the connector key shown in My Accountant (Connect > Tally > Add connector):
       powershell -ExecutionPolicy Bypass -File .\install.ps1 -Key mak_your_key_here
     If Tally runs on another PC, add:  -TallyUrl http://THAT-PC-IP:9000
  5. In My Accountant, Connect > Tally shows the connector Online and lists Tally's open companies.

Remove
  powershell -ExecutionPolicy Bypass -File .\uninstall.ps1   (then withdraw the key in My Accountant)

Log file
  C:\ProgramData\MyAccountantTally\connector.log
