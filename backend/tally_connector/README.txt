My Accountant - Tally connector
================================

What it does
  Lets My Accountant read from Tally (Tally.ERP 9 or any TallyPrime release) on your office PC or server.
  It only calls out to __SERVER_URL__ over HTTPS. Nothing on your network is opened to the internet,
  and Tally never goes online. It reads only: the connector itself refuses any request that
  would write into Tally (it passes on only Tally "Export" requests). It runs in the background
  under Windows' low-privilege LOCAL SERVICE account.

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
