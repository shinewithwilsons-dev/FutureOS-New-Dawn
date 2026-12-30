## 13. Control Centre

**Control Centre** holds all everyday settings. You can search it from the top.

| Page | What's there |
|---|---|
| Home | Your PC at a glance: memory, disk, battery, protection, and the offline AI setting (Assistant) |
| Look | Light or dark, accent colour, see-through look, names on the bottom bar, wallpaper |
| Wi-Fi | Networks and passwords |
| Display and sound | Volume, screens, text size, night light, tablet and touch |
| Apps | Every program on the PC, with **Uninstall** for the ones you added |
| Hardware and drivers | Graphics card, devices, drives and USB, with the driver each one uses |
| Updates | Install updates, turn automatic security updates on or off |
| Snapshots | Save and restore the system's state ([section 14](#14-snapshots-and-backup)) |
| Backup | Copy your files to a USB drive ([section 14](#14-snapshots-and-backup)) |
| Security | Firewall, Future Shield, privacy |
| System tools | Shortcuts to System Monitor, system information, disks, printers, Bluetooth, users and more |
| Language and keyboard | The language of the desktop and the Future apps, the keyboard, and how dates and numbers look |
| About | Version, PC name, hardware |

### Language and keyboard
29 choices, from Arabic to Ukrainian. Changing it asks for your password, and works fully after you log out and in again.
- The desktop, its settings and the programs from Debian are translated by their own teams.
- **The Future apps are translated into Spanish, French, German, Polish and Arabic.** These are first drafts made by a computer. Nobody who speaks the language has checked them yet, so expect mistakes. In every other language the Future apps stay in English.
- Arabic and Hebrew run from right to left.
- Ultron's voice speaks and understands English only.

### Apps: view and uninstall programs
- **Apps** lists every program in the app menu with its type, version and size.
  - **App:** installed from Debian.
  - **App from Flathub:** installed from the Flathub store.
  - **Windows program:** installed with Wine.
- Click **Uninstall** to remove one:
  - Your own files and settings are kept.
  - A snapshot is taken first, so you can undo the removal in **Snapshots**.
  - If other parts would go with it, they're listed before you agree.
- Parts of FutureOS New Dawn itself, such as the desktop, the browser and Shield, can't be removed here. Tick **Show parts of FutureOS New Dawn** to see them.
- **Get more apps** opens the app store.

### Hardware and drivers
- **Graphics:** your graphics card and the driver it uses.
  - If you have an NVIDIA card, **Install the NVIDIA driver** adds NVIDIA's own faster driver. Restart afterwards.
  - With Secure Boot on, you may need to turn Secure Boot off for the NVIDIA driver to load.
- **Parts without a driver** are listed in red. Most start working after updates. Some Wi-Fi cards and cameras need a driver from the maker.
- **Devices:** every part inside the PC and its driver.
- **Drives** and **Plugged in (USB)** show your disks and USB devices.

### Fans and temperature
Open **Control Centre → Fans and temperature** to see every fan your PC shares, how fast it turns, and how hot each part is. The drawn fans turn in step with the real ones, and the hottest part is at the top of the list. Ultron shows the same figures on the command screen, under **System**.

You can choose how each fan runs:
- **Automatic:** the PC decides. This is how every fan starts.
- **Follow the temperature:** pick a temperature to watch, then choose **Quiet**, **Balanced** or **Full**, or shape the line yourself. Drag a point, or press Tab to reach it and use the arrow keys.
- **Fixed speed:** the fan always turns at the speed you set.

Press **Save** and type your password. To undo everything, press **Put every fan on automatic**.

To keep your PC safe:
- A fan you control never goes below 25 %.
- It runs at full speed if the processor, the graphics card or the temperature it follows gets too hot.
- If a fan stops turning or a sensor stops answering, the PC's own control takes over again. The same happens while the PC sleeps.

**No fans shown?** On a desktop PC, press **Look for fans**. Many laptops, servers and virtual PCs don't share their fans, and that's fine: the PC still runs them itself. Some fans can be seen but not changed.

### System tools
One-click links to the PC's own tools:
- System Monitor, to see what's running and end a frozen program
- System information
- Disks and partitions
- Printers, Bluetooth and users
- Network, power, keyboard, mouse and touchpad
- Date and time, default apps and start-up apps
- Terminal and all settings

### Tablet and touch
- **Tablet mode:**
  - **Automatic** (the default) switches to bigger buttons and spacing when you fold or detach the keyboard.
  - You can also choose **Always on** or **Off**.
- **On-screen keyboard:** pops up when you tap a text box and no keyboard is attached.
- **Rotation:** the screen turns with the device when it has a rotation sensor.

---
