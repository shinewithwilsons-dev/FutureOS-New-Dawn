// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// The FutureOS New Dawn desktop: one floating glass bar along the bottom.
var bar = new Panel
bar.location = "bottom"
bar.height = 2 * Math.ceil(gridUnit * 3.3 / 2)
bar.floating = true

// very wide screens: keep the bar in the middle instead of across the whole desk
const screen = screenGeometry(bar.screen)
const widest = Math.ceil(screen.height * 21 / 9)
if (screen.width > widest) {
    bar.alignment = "center"
    bar.minimumLength = widest
    bar.maximumLength = widest
}

const menu = bar.addWidget("org.kde.plasma.kickoff")
menu.currentConfigGroup = ["General"]
menu.writeConfig("applicationsDisplay", 0)               // every app as an icon with its name underneath
bar.addWidget("org.kde.plasma.pager")
bar.addWidget("org.futureos.apps")                      // pinned apps and windows, with their names underneath
bar.addWidget("org.kde.plasma.marginsseparator")
// people who write Chinese, Japanese, Korean or an Indian language need the typing helper
if (["as", "bn", "bo", "brx", "doi", "gu", "hi", "ja", "kn", "ko", "kok", "ks", "lep", "mai", "ml", "mni", "mr", "ne",
     "or", "pa", "sa", "sat", "sd", "si", "ta", "te", "th", "ur", "vi", "zh_CN", "zh_TW"].indexOf(languageId) !== -1)
    bar.addWidget("org.kde.plasma.kimpanel")
for (const name of ["systemtray", "digitalclock", "showdesktop"])
    bar.addWidget("org.kde.plasma." + name)

for (const desk of desktopsForActivity(currentActivity()))
    desk.wallpaperPlugin = "org.kde.image"
