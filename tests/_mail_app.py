"""A small real mail program (GTK) for the screen-control tests, run by the system's Python on the test's own display.
A message is a JSON object {"from", "subject", "body"} of the file given first; one that is sent is written, a line
each, to the file given second. `--reply-is NAME` names the reply button otherwise."""
import json
import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

ARGS = sys.argv[1:]
REPLY = ARGS.pop(ARGS.index("--reply-is") + 1) if "--reply-is" in ARGS else "Reply"
INBOX, SENT = json.load(open(ARGS[0], encoding="utf-8")), ARGS[1]


class Mail(Gtk.Window):
    def __init__(self):
        super().__init__(title="Inbox - Post")
        self.set_default_size(700, 500)
        self.open_one = None
        bar = Gtk.Box(spacing=6)
        self.reply = Gtk.Button(label=REPLY, sensitive=False)
        self.reply.connect("clicked", lambda _b: Write(self.open_one).show_all())
        bar.pack_start(self.reply, False, False, 0)
        rows = Gtk.ListBox()
        for message in INBOX:
            row = Gtk.ListBoxRow()
            row.message = message
            row.add(Gtk.Label(label=f"{message['from']}: {message['subject']}", xalign=0))
            row.get_accessible().set_name(f"{message['from']}: {message['subject']}")
            rows.add(row)
        rows.connect("row-activated", self.read)
        self.body = Gtk.TextView(editable=False)
        self.body.get_accessible().set_name("Message")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for part, fills in ((bar, False), (rows, True), (self.body, True)):
            box.pack_start(part, fills, fills, 0)
        self.add(box)
        self.connect("destroy", Gtk.main_quit)

    def read(self, _rows, row):
        self.open_one = row.message
        self.body.get_buffer().set_text(row.message["body"])
        self.reply.set_sensitive(True)
        self.set_title(f"{row.message['subject']} - Post")


class Write(Gtk.Window):
    def __init__(self, to):
        super().__init__(title=f"Write: Re: {to['subject']}")
        self.set_default_size(600, 400)
        grid = Gtk.Grid(row_spacing=6, column_spacing=6)
        self.to, self.subject, self.body = Gtk.Entry(text=to["from"], hexpand=True), Gtk.Entry(text=f"Re: {to['subject']}"), Gtk.TextView(vexpand=True)
        for n, (said, field) in enumerate((("To", self.to), ("Subject", self.subject), ("Text", self.body))):
            label = Gtk.Label(label=said)
            label.set_mnemonic_widget(field)
            grid.attach(label, 0, n, 1, 1)
            grid.attach(field, 1, n, 1, 1)
        send = Gtk.Button(label="Send")
        send.connect("clicked", self.send)
        grid.attach(send, 1, 3, 1, 1)
        self.add(grid)

    def send(self, _button):
        text = self.body.get_buffer()
        with open(SENT, "a", encoding="utf-8") as sent:
            sent.write(json.dumps({"to": self.to.get_text(), "subject": self.subject.get_text(),
                                   "body": text.get_text(*text.get_bounds(), False)}) + "\n")
        self.destroy()


Mail().show_all()
Gtk.main()
