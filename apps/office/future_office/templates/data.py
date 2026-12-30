# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Data templates: tables that belong together, with forms and saved searches. The rows in them are made-up examples."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from ..datafile import DataFile
from ..i18n import tr as _
from . import template


def day(n: int) -> str:
    return (dt.date.today() + dt.timedelta(days=n)).isoformat()


def build(path, tables: list, searches=(), forms=()) -> None:
    """tables: (name, fields, rows). A link in a row is the number of the row it points to."""
    Path(path).unlink(missing_ok=True)
    d = DataFile(path)
    try:
        for name, fields, rows in tables:
            d.add_table(name, fields)
            names = [f["name"] for f in d.fields(name)]
            d.add_many(name, [dict(zip(names, r)) for r in rows])
        for s in searches:
            d.save_search(*s)
        for name, table, fields in forms:
            d.save_form(name, table, fields)
        d.forget()
    finally:
        d.close()


@template("data", "contacts", "Contacts", "Home", "address book people phone friends")
def contacts(path):
    c = _("Contacts")
    build(path, [(c, [_("Name"), (_("Group"), "choice", [_("Family"), _("Friends"), _("Work"), _("Trades")]), _("Phone"), _("Email"), (_("Address"), "note"), (_("Birthday"), "date"), (_("Favourite"), "yesno"), (_("Notes"), "note")],
                  [(_("Alex Example"), _("Friends"), "01632 960001", "alex@example.com", _("1 Sample Street, Anytown"), "1990-04-12", 1, ""), (_("Kim Placeholder"), _("Work"), "01632 960002", "kim@example.com", "", None, 0, _("Office on the second floor")), (_("Bright Spark Electrics"), _("Trades"), "01632 960003", "", "", None, 0, _("Fitted the kitchen lights"))])],
          [(_("Favourites"), c, [[_("Favourite"), "yes"]], [[_("Name"), False]]), (_("Family and friends"), c, [[_("Group"), "is", _("Family")], [_("Group"), "is", _("Friends")]], [[_("Name"), False]], "any")],
          [(_("Contact card"), c, [_("Name"), _("Group"), _("Phone"), _("Email"), _("Address"), _("Birthday"), _("Notes")])])


@template("data", "inventory", "Stock and suppliers", "Business", "inventory warehouse products")
def inventory(path):
    s, i = _("Suppliers"), _("Items")
    build(path, [(s, [_("Company"), _("Person"), _("Phone"), _("Email")], [(_("Northern Timber"), _("Lee"), "01632 960010", "lee@example.com"), (_("Best Fixings"), _("Mo"), "01632 960011", "mo@example.com")]),
                 (i, [_("Item"), _("Code"), (_("Supplier"), "link", s), (_("In stock"), "number"), (_("Order when at"), "number"), (_("Cost"), "money"), (_("Selling price"), "money"), _("Place")],
                  [(_("Oak board, 2 m"), "T-01", 1, 14, 5, 18, 29.5, _("Rack 1")), (_("Pine board, 2 m"), "T-02", 1, 3, 10, 6.5, 11, _("Rack 1")), (_("Screws, box"), "F-01", 2, 40, 12, 2.1, 4.5, _("Drawer 3"))])],
          [(_("Running low"), i, [[_("In stock"), "under", 6]], [[_("In stock"), False]]), (_("Dearest first"), i, [], [[_("Selling price"), True]])],
          [(_("New item"), i, [_("Item"), _("Code"), _("Supplier"), _("In stock"), _("Cost"), _("Selling price")])])


@template("data", "assets", "Things we own", "Business", "assets equipment insurance warranty")
def assets(path):
    a = _("Things")
    build(path, [(a, [_("Thing"), (_("Kind"), "choice", [_("Computer"), _("Furniture"), _("Tool"), _("Vehicle"), _("Other")]), _("Serial number"), _("Who has it"), (_("Bought"), "date"), (_("Cost"), "money"), (_("Guarantee ends"), "date"), (_("State"), "choice", [_("Good"), _("Needs repair"), _("Got rid of")]), (_("Notes"), "note")],
                  [(_("Laptop"), _("Computer"), "SN-0001", _("Front desk"), day(-400), 620, day(330), _("Good"), ""), (_("Drill"), _("Tool"), "SN-0002", _("Workshop"), day(-900), 95, day(-170), _("Needs repair"), _("Switch sticks")), (_("Meeting table"), _("Furniture"), "", _("Meeting room"), day(-1500), 340, None, _("Good"), "")])],
          [(_("Needs repair"), a, [[_("State"), "is", _("Needs repair")]], []), (_("Guarantee ends within a year"), a, [[_("Guarantee ends"), "coming", 365]], [[_("Guarantee ends"), False]])],
          [(_("Record a thing"), a, [_("Thing"), _("Kind"), _("Serial number"), _("Who has it"), _("Bought"), _("Cost"), _("Guarantee ends")])])


@template("data", "events", "Event organiser", "Business", "conference festival guests bookings")
def events(path):
    e, g = _("Events"), _("Guests")
    build(path, [(e, [_("Event"), (_("Date"), "date"), _("Place"), (_("Room for"), "number"), (_("Cost"), "money"), (_("State"), "choice", [_("Planning"), _("Booked"), _("Finished")]), (_("Notes"), "note")],
                  [(_("Summer open day"), day(45), _("Main hall"), 120, 450, _("Booked"), ""), (_("Volunteer evening"), day(12), _("Small room"), 25, 60, _("Planning"), _("Need a kettle"))]),
                 (g, [_("Guest"), (_("Event"), "link", e), _("Email"), (_("Coming"), "choice", [_("Yes"), _("No"), _("Maybe")]), (_("People"), "number"), _("Food needs"), (_("Paid"), "yesno")],
                  [(_("Alex Example"), 1, "alex@example.com", _("Yes"), 2, _("Vegetarian"), 1), (_("Kim Placeholder"), 1, "kim@example.com", _("Maybe"), 1, "", 0), (_("Jo Sample"), 2, "jo@example.com", _("Yes"), 1, "", 0)])],
          [(_("Coming up"), e, [[_("Date"), "coming", 60]], [[_("Date"), False]]), (_("Not paid yet"), g, [[_("Coming"), "is", _("Yes")], [_("Paid"), "no"]], [[_("Guest"), False]])],
          [(_("Guest booking"), g, [_("Guest"), _("Event"), _("Email"), _("Coming"), _("People"), _("Food needs")])])


@template("data", "library", "Books and collections", "Home", "library loans films records reading")
def library(path):
    b, l = _("Books"), _("Lent out")
    build(path, [(b, [_("Title"), _("Author"), (_("Kind"), "choice", [_("Story"), _("Facts"), _("Children"), _("Cooking"), _("Travel")]), (_("Year"), "number"), _("Shelf"), (_("Read"), "yesno"), (_("Stars"), "choice", ["★", "★★", "★★★", "★★★★", "★★★★★"]), (_("Notes"), "note")],
                  [(_("Pride and Prejudice"), "Jane Austen", _("Story"), 1813, "A1", 1, "★★★★★", ""), (_("The Time Machine"), "H. G. Wells", _("Story"), 1895, "A1", 0, None, ""), (_("On the Origin of Species"), "Charles Darwin", _("Facts"), 1859, "B2", 0, None, "")]),
                 (l, [_("Who has it"), (_("Book"), "link", b), (_("Lent on"), "date"), (_("Due back"), "date"), (_("Back"), "yesno")], [(_("Alex Example"), 1, day(-20), day(10), 0)])],
          [(_("Not read yet"), b, [[_("Read"), "no"]], [[_("Title"), False]]), (_("Still out"), l, [[_("Back"), "no"]], [[_("Due back"), False]])],
          [(_("Add a book"), b, [_("Title"), _("Author"), _("Kind"), _("Year"), _("Shelf")]), (_("Lend a book"), l, [_("Who has it"), _("Book"), _("Lent on"), _("Due back")])])


@template("data", "tasks", "Tasks and projects", "Work", "jobs to do team")
def tasks(path):
    p, t = _("Projects"), _("Tasks")
    build(path, [(p, [_("Project"), _("Leader"), (_("Starts"), "date"), (_("Ends"), "date"), (_("Notes"), "note")], [(_("New website"), _("Sam"), day(-20), day(40), ""), (_("Office move"), _("Priya"), day(5), day(80), "")]),
                 (t, [_("Task"), (_("Project"), "link", p), _("Who"), (_("How urgent"), "choice", [_("High"), _("Medium"), _("Low")]), (_("By when"), "date"), (_("Finished"), "yesno"), (_("Notes"), "note")],
                  [(_("Write the front page"), 1, _("Sam"), _("High"), day(3), 0, ""), (_("Choose pictures"), 1, _("Priya"), _("Medium"), day(9), 0, ""), (_("Measure the rooms"), 2, _("Lee"), _("Low"), day(-4), 1, "")])],
          [(_("Still to do"), t, [[_("Finished"), "no"]], [[_("By when"), False]]), (_("Due this week"), t, [[_("Finished"), "no"], [_("By when"), "coming", 7]], [[_("By when"), False]]), (_("Urgent"), t, [[_("Finished"), "no"], [_("How urgent"), "is", _("High")]], [])],
          [(_("New task"), t, [_("Task"), _("Project"), _("Who"), _("How urgent"), _("By when"), _("Notes")])])


@template("data", "students", "Students and classes", "School", "pupils teacher marks college")
def students(path):
    c, s, m = _("Classes"), _("Students"), _("Marks")
    build(path, [(c, [_("Class"), _("Teacher"), _("Room"), _("Times")], [(_("Maths, year 8"), _("Mr Ade"), "12", _("Mon and Wed 10:00")), (_("Art, year 8"), _("Ms Bell"), "3", _("Fri 13:30"))]),
                 (s, [_("Student"), (_("Class"), "link", c), (_("Born"), "date"), _("Parent or carer"), _("Phone"), (_("Health and food needs"), "note")], [(_("Amir K"), 1, "2013-02-11", _("Mrs K"), "01632 960020", ""), (_("Beth J"), 1, "2013-06-30", _("Mr J"), "01632 960021", _("Nut allergy")), (_("Callum R"), 2, "2012-11-05", _("Ms R"), "01632 960022", "")]),
                 (m, [_("Work"), (_("Student"), "link", s), (_("Date"), "date"), (_("Mark"), "number"), (_("Out of"), "number"), (_("Comment"), "note")], [(_("Fractions test"), 1, day(-10), 17, 20, _("Good work")), (_("Fractions test"), 2, day(-10), 19, 20, "")])],
          [(_("Health and food needs"), s, [[_("Health and food needs"), "filled"]], [[_("Student"), False]]), (_("Latest marks"), m, [[_("Date"), "past", 30]], [[_("Date"), True]])],
          [(_("New student"), s, [_("Student"), _("Class"), _("Born"), _("Parent or carer"), _("Phone"), _("Health and food needs")]), (_("Record a mark"), m, [_("Work"), _("Student"), _("Date"), _("Mark"), _("Out of"), _("Comment")])])


@template("data", "recipes", "Recipe collection", "Home", "cooking food kitchen meals")
def recipes(path):
    r, i = _("Recipes"), _("Ingredients")
    build(path, [(r, [_("Dish"), (_("Meal"), "choice", [_("Breakfast"), _("Main meal"), _("Pudding"), _("Snack"), _("Baking")]), (_("Feeds"), "number"), (_("Minutes"), "number"), (_("Vegetarian"), "yesno"), (_("How to make it"), "note"), (_("Favourite"), "yesno")],
                  [(_("Tomato soup"), _("Main meal"), 4, 35, 1, _("Soften the onion in oil. Add the tomatoes and stock. Cook for 20 minutes, then blend."), 1), (_("Oat biscuits"), _("Baking"), 16, 30, 1, _("Melt the butter and syrup. Stir in the oats and flour. Bake at 170 °C for 15 minutes."), 0), (_("Chicken tray bake"), _("Main meal"), 4, 55, 0, _("Put everything in one tray with oil and herbs. Roast at 200 °C for 45 minutes."), 0)]),
                 (i, [_("Ingredient"), (_("Dish"), "link", r), _("How much")], [(_("Tomatoes"), 1, "800 g"), (_("Onion"), 1, "1"), (_("Vegetable stock"), 1, "500 ml"), (_("Oats"), 2, "150 g"), (_("Butter"), 2, "100 g"), (_("Chicken thighs"), 3, "8"), (_("Potatoes"), 3, "600 g")])],
          [(_("Quick, under 40 minutes"), r, [[_("Minutes"), "under", 40]], [[_("Minutes"), False]]), (_("Vegetarian"), r, [[_("Vegetarian"), "yes"]], [[_("Dish"), False]]), (_("Favourites"), r, [[_("Favourite"), "yes"]], [])],
          [(_("Recipe card"), r, [_("Dish"), _("Meal"), _("Feeds"), _("Minutes"), _("How to make it")])])


@template("data", "orders", "Orders and customers", "Business", "sales shop invoices products")
def orders(path):
    c, p, o = _("Customers"), _("Products"), _("Orders")
    build(path, [(c, [_("Customer"), _("Phone"), _("Email"), (_("Address"), "note")], [(_("Green Lane School"), "01632 960030", "office@example.com", _("Green Lane, Anytown")), (_("The Corner Café"), "01632 960031", "cafe@example.com", "")]),
                 (p, [_("Product"), (_("Price"), "money"), (_("For sale"), "yesno")], [(_("Oak shelf"), 35, 1), (_("Pine table"), 220, 1), (_("Bird box"), 18.5, 1)]),
                 (o, [_("Order number"), (_("Customer"), "link", c), (_("Product"), "link", p), (_("How many"), "number"), (_("To pay"), "money"), (_("Ordered"), "date"), (_("State"), "choice", [_("New"), _("Making"), _("Sent"), _("Finished")]), (_("Paid"), "yesno")],
                  [("1001", 1, 1, 6, 210, day(-18), _("Sent"), 1), ("1002", 2, 2, 4, 880, day(-6), _("Making"), 0), ("1003", 1, 3, 10, 185, day(-1), _("New"), 0)])],
          [(_("Not paid yet"), o, [[_("Paid"), "no"]], [[_("Ordered"), False]]), (_("This month"), o, [[_("Ordered"), "month"]], [[_("Ordered"), True]]), (_("Waiting to go out"), o, [[_("State"), "is", _("New")], [_("State"), "is", _("Making")]], [[_("Ordered"), False]], "any")],
          [(_("New order"), o, [_("Order number"), _("Customer"), _("Product"), _("How many"), _("To pay"), _("Ordered"), _("State")]), (_("New customer"), c, [_("Customer"), _("Phone"), _("Email"), _("Address")])])


@template("data", "members", "Club members", "Business", "charity society subscriptions volunteers")
def members(path):
    m, p = _("Members"), _("Payments")
    build(path, [(m, [_("Member"), _("Phone"), _("Email"), (_("Joined"), "date"), (_("Kind"), "choice", [_("Adult"), _("Junior"), _("Family"), _("Helper")]), (_("Renews on"), "date"), (_("Can send news"), "yesno")],
                  [(_("Alex Example"), "01632 960001", "alex@example.com", day(-700), _("Adult"), day(20), 1), (_("The Sample family"), "01632 960004", "sample@example.com", day(-90), _("Family"), day(275), 0)]),
                 (p, [_("For"), (_("Member"), "link", m), (_("Date"), "date"), (_("Amount"), "money"), (_("How"), "choice", [_("Cash"), _("Card"), _("Bank")])], [(_("Yearly fee"), 1, day(-345), 25, _("Bank")), (_("Yearly fee"), 2, day(-90), 45, _("Card"))])],
          [(_("Renewing in the next month"), m, [[_("Renews on"), "coming", 31]], [[_("Renews on"), False]]), (_("Can send news"), m, [[_("Can send news"), "yes"]], [])],
          [(_("Join the club"), m, [_("Member"), _("Phone"), _("Email"), _("Joined"), _("Kind"), _("Can send news")])])
