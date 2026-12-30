## 15. FutureOS New Dawn Server

FutureOS New Dawn Server is a separate edition for servers. It has no desktop and is managed from a web browser.

- **Install:** the same as [section 3](#3-installing-futureos-new-dawn), with a text installer.
- **Manage it:** open `https://SERVER-ADDRESS:9090` in a browser on another computer and log in with a user account on the server. The **FutureOS New Dawn** page shows:
  - **Future Shield:** real-time protection, scanner, definitions, firewall and vault. **Scan now** checks /home, /srv, /var/www and /tmp.
  - **Updates:** automatic security updates and updates waiting. **Install updates** takes a snapshot first.
  - **Snapshots:** the latest snapshots, plus **Take a snapshot**.
  - **This server:** uptime, memory, disk and encryption.
- **Remote login:** SSH on port 22.
- **Firewall:** only SSH (22) and the control panel (9090) are open by default.

Every action that changes the server asks for an administrator password.

---
