// Makes Paste (Ctrl+V) and Undo (Ctrl+Z) in Dolphin use Future Copy.
//
// Dolphin always loads the "overlay icon" add-ons, a public KDE interface for small marks on file icons.
// This one never shows a mark. It only takes the place of the two slots behind Dolphin's own menu entries,
// and hands back to them whenever Future Copy is switched off, is not installed, or is not the right tool:
// text or pictures on the clipboard, and everything that is not a file on this computer.
// If a new Dolphin works differently inside, the add-on finds nothing to hold on to and does nothing.
#include <KIO/CommandLauncherJob>
#include <KIO/FileUndoManager>
#include <KActionCollection>
#include <KFileItem>
#include <KXmlGuiWindow>
#include <KOverlayIconPlugin>
#include <QAction>
#include <QApplication>
#include <QClipboard>
#include <QDateTime>
#include <QDir>
#include <QEvent>
#include <QFile>
#include <QFileInfo>
#include <QFileSystemWatcher>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMainWindow>
#include <QMenu>
#include <QMimeData>
#include <QPointer>
#include <QStandardPaths>
#include <QTimer>
#include <dlfcn.h>
#include <functional>

namespace {
const char PROGRAM[] = "/usr/local/bin/future-copy-window";

// Which folder a view shows, whether it is the one in use, and what is selected in it.
struct Views {
    QUrl (*url)(const void *) = nullptr;
    bool (*active)(const void *) = nullptr;
    KFileItemList (*selected)(const void *) = nullptr;
    Views() {
        void *lib = dlopen("libdolphinprivate.so.6", RTLD_LAZY | RTLD_NOLOAD);
        auto find = [lib](const char *n) { return lib ? dlsym(lib, n) : nullptr; };
        url = reinterpret_cast<decltype(url)>(find("_ZNK11DolphinView3urlEv"));
        active = reinterpret_cast<decltype(active)>(find("_ZNK11DolphinView8isActiveEv"));
        selected = reinterpret_cast<decltype(selected)>(find("_ZNK11DolphinView13selectedItemsEv"));
    }
    bool ok() const { return url && active && selected; }
    QWidget *current(QWidget *window) const {
        const auto all = window->findChildren<QWidget *>();
        for (QWidget *w : all) if (w->inherits("DolphinView") && w->isVisible() && active(w)) return w;
        return nullptr;
    }
};

bool switchedOn() {
    QFile f(QStandardPaths::writableLocation(QStandardPaths::GenericConfigLocation) + QStringLiteral("/future-os/files.json"));
    const bool on = !f.open(QIODevice::ReadOnly) || QJsonDocument::fromJson(f.readAll()).object().value(QStringLiteral("future_copy")).toBool(true);
    return on && QFileInfo(QLatin1String(PROGRAM)).isExecutable();
}

QString undoLog() { return QStandardPaths::writableLocation(QStandardPaths::GenericStateLocation) + QStringLiteral("/future-os/future-copy-undo"); }

QDateTime started() {
    QFile f(QStringLiteral("/proc/uptime"));
    return f.open(QIODevice::ReadOnly) ? QDateTime::currentDateTime().addSecs(-qint64(f.readAll().split(' ').value(0).toDouble())) : QDateTime::currentDateTime();
}
}

class FutureCopyPlugin : public KOverlayIconPlugin {
    Q_OBJECT
    Q_PLUGIN_METADATA(IID "org.futureos.futurecopy")

public:
    FutureCopyPlugin() {
        if (!m_views.ok()) return;
        qApp->installEventFilter(this);
        auto undo = KIO::FileUndoManager::self();
        // Whatever was done last is what Ctrl+Z takes back.
        connect(undo, &KIO::FileUndoManager::undoTextChanged, this, [this, undo] {
            m_other = undo->isUndoAvailable() ? QDateTime::currentDateTime() : QDateTime();
            soon();
        });
        connect(undo, &KIO::FileUndoManager::undoAvailable, this, [this](bool yes) { if (!yes) m_other = QDateTime(); soon(); });
        m_started = started();
        const QString dir = QFileInfo(undoLog()).path();
        QDir().mkpath(dir);
        m_watch.addPath(dir);
        connect(&m_watch, &QFileSystemWatcher::directoryChanged, this, &FutureCopyPlugin::soon);
        soon();
    }

    QStringList getOverlays(const QUrl &) override { return {}; }

protected:
    bool eventFilter(QObject *o, QEvent *e) override {
        if ((e->type() == QEvent::Show || e->type() == QEvent::WindowActivate) && o->isWidgetType()) {
            if (o->inherits("DolphinMainWindow")) soon();
            else if (e->type() == QEvent::Show && o->inherits("DolphinContextMenu")) menu(static_cast<QMenu *>(o));
        }
        return false;
    }

private:
    void soon() {
        if (m_waiting) return;
        m_waiting = true;
        QTimer::singleShot(0, this, [this] { m_waiting = false; attach(); });
    }

    bool ours() const {
        const QFileInfo log(undoLog());
        return switchedOn() && log.exists() && log.lastModified() >= m_started && (!m_other.isValid() || log.lastModified() > m_other);
    }

    // The window lists its menu entries here; they are not its children.
    static QList<QAction *> actions(QWidget *window, const QString &name) {
        auto *w = qobject_cast<KXmlGuiWindow *>(window);
        QAction *a = w ? w->actionCollection()->action(name) : nullptr;
        return a ? QList<QAction *>{a} : QList<QAction *>{};
    }

    // Replaces what one menu entry does. The old slot is called by name when it is needed.
    void take(QWidget *window, const QString &name, std::function<void()> then) {
        const auto all = actions(window, name);
        for (QAction *a : all) {
            if (a->property("futureCopy").toBool() || !disconnect(a, &QAction::triggered, window, nullptr)) continue;
            a->setProperty("futureCopy", true);
            connect(a, &QAction::triggered, this, then);
        }
    }

    void attach() {
        const auto all = QApplication::topLevelWidgets();
        for (QWidget *w : all) {
            if (!w->inherits("DolphinMainWindow")) continue;
            if (!w->property("futureCopy").toBool()) {
                if (!switchedOn()) continue;            // switched off: Dolphin is left exactly as it is
                const QMetaObject *m = w->metaObject();
                if (m->indexOfMethod("paste()") < 0 || m->indexOfMethod("pasteIntoFolder()") < 0 || m->indexOfMethod("undo()") < 0) continue;
                w->setProperty("futureCopy", true);
                take(w, QStringLiteral("edit_paste"), [this, w] { paste(w, false); });
                take(w, QStringLiteral("edit_undo"), [this, w] {
                    if (ours()) start({QStringLiteral("undo")}, w, "undo"); else QMetaObject::invokeMethod(w, "undo");
                });
            }
            auto kio = KIO::FileUndoManager::self();
            const auto undos = actions(w, QStringLiteral("edit_undo"));
            for (QAction *a : undos) {
                if (!a->property("futureCopy").toBool()) continue;
                const bool o = ours();
                a->setEnabled(o || kio->isUndoAvailable());
                a->setText(o ? QStringLiteral("Undo: Future Copy") : kio->undoText());
            }
        }
    }

    // Right-click on a folder: "Paste into this folder" is made anew for each menu.
    void menu(QMenu *m) {
        QWidget *window = nullptr;
        const auto all = QApplication::topLevelWidgets();
        for (QWidget *w : all) if (w->inherits("DolphinMainWindow") && w->property("futureCopy").toBool() && (!window || w->isActiveWindow() || w->isAncestorOf(m))) window = w;
        if (!window) return;
        const auto entries = m->actions();
        for (QAction *a : entries) {
            if (a->parent() != m || a->icon().name() != QLatin1String("edit-paste") || !disconnect(a, &QAction::triggered, window, nullptr)) continue;
            connect(a, &QAction::triggered, this, [this, window] { paste(window, true); });
        }
    }

    void paste(QWidget *window, bool into) {
        if (!future(window, into)) QMetaObject::invokeMethod(window, into ? "pasteIntoFolder" : "paste");
    }

    bool future(QWidget *window, bool into) {
        const QMimeData *clip = QApplication::clipboard()->mimeData();
        QWidget *view = m_views.current(window);
        if (!switchedOn() || !view || !clip || !clip->hasUrls()) return false;
        const auto urls = clip->urls();
        for (const QUrl &u : urls) if (!u.isLocalFile()) return false;
        QUrl folder = m_views.url(view);
        if (into) {
            const KFileItemList items = m_views.selected(view);
            if (items.count() != 1 || !items.first().isDir()) return false;
            folder = items.first().url();
        }
        if (!folder.isLocalFile()) return false;
        start({QStringLiteral("paste"), folder.toLocalFile()}, window, into ? "pasteIntoFolder" : "paste");
        return true;
    }

    // Started the way menus start programs, so that its window may come to the front.
    void start(const QStringList &args, QWidget *window, const char *otherwise) {
        auto job = new KIO::CommandLauncherJob(QLatin1String(PROGRAM), args);
        job->setDesktopName(QStringLiteral("future-copy"));
        connect(job, &KJob::result, this, [w = QPointer<QWidget>(window), otherwise](KJob *j) {
            if (j->error() && w) QMetaObject::invokeMethod(w, otherwise);
        });
        job->start();
    }

    Views m_views;
    QFileSystemWatcher m_watch;
    QDateTime m_started, m_other;
    bool m_waiting = false;
};

#include "futurecopy.moc"
