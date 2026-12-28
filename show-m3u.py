#!/usr/bin/env python3

import os
import re
import sys
import json
import argparse
from pathlib import Path
from typing import List, Dict, Any

import tkinter as tk
from tkinter import ttk
from tkinter import filedialog
from tkinter import N, S, E, W

import subprocess

from configparser import ConfigParser

def parse_m3u(path: str) -> Dict[str, Any]:
    """
    Parse an M3U playlist into a list of dicts:
      {
        "extinf": str | None,   # raw #EXTINF line info/duration/title?
        "duration": float | None,
        "title": str | None,
        "url": str,
        "metadata": dict,      # parsed attributes from #EXTINF or #EXTGRP etc.
        "line_number": int,
        "raw": str
      }
    """
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    lines = text.splitlines()

    ftype = "single"
    entries = []
    multentries = []
    pltitle = None
    pending = {"duration": None, "title": None, "metadata": {}, "line_number": None}

    def split_metadata(line: str):
        """Parse name="value" attributes from a line."""
        meta = {}
        for m in re.finditer(r'([A-Za-z0-9_-]+)=(?:"([^"]*)"|(.+))', line):
            key = m.group(1)
            value = m.group(2) if m.group(2) is not None else m.group(3).strip()
            meta[key] = value
        return meta

    i = 0
    while i < len(lines):
        raw = lines[i].rstrip("\n")
        line_no = i + 1
        stripped = raw.strip()
        i += 1

        if not stripped or stripped.startswith("#EXTM3U"):
            continue

        if stripped.startswith("#EXTINF:"):
            # Format: #EXTINF:-1 attrs="value",Title
            rest = stripped[len("#EXTINF:"):]
            # split duration from title+attributes (first comma)
            if "," in rest:
                head, tail = rest.split(",", 1)
                pending["title"] = tail.strip()
            else:
                try:
                    pending["duration"] = float(rest.strip())
                except ValueError:
                    pending["duration"] = None
            pending["line_number"] = line_no
            continue

        if stripped.startswith("#PLAYLIST:"):
            # Could mean file is metaplaylist
            if (not pltitle) and (ftype == "single"):
                pltitle = stripped.split(":", 1)[1]
            elif ftype == "single":
                ftype = "multiple"
                multentries.append({"title": pltitle, "entries": entries})
                pltitle = stripped.split(":", 1)[1]
                entries = []
            else:
                multentries.append({"title": pltitle, "entries": entries})
                pltitle = stripped.split(":", 1)[1]
                entries = []


        if stripped.startswith("#EXT"):
            # Other tags: keep as metadata-like line, but do not consume a URL
            pending["metadata"].update(split_metadata(stripped.split(":", 1)[1]))
            continue

        if stripped.startswith("#"):
            # An octothorpe without EXT right behind is a comment
            continue

        # Non-comment line = URL
        url = stripped
        if url:
            entries.append({
                "extinf": pending["title"],
                "duration": pending["duration"],
                "title": pending["title"],
                "url": url,
                "metadata": pending["metadata"],
                "line_number": pending["line_number"],
                "raw": raw,
            })
            pending = {"duration": None, "title": None, "metadata": {}, "line_number": None}

    if ftype == "multiple":
        multentries.append({"title": pltitle, "entries": entries})
        entries = multentries
        pltitle = path
    elif not pltitle:
        pltitle = path
    return {"type": ftype, "title": pltitle, "entries": entries}


def wrapped_m3u(path):
    if Path(path).is_file():
        res = parse_m3u(path)
        return {"file": {"type": res["type"], "filename": path, "title": res["title"], "contents": res["entries"]}}
    else:
        return {"file": {"type": "single", "filename": path, "title": path, "contents": []}}


def m3us_in_dir(dirnam):
    res = []
    directory = Path(dirnam)
    for child in sorted(directory.glob("*.m3u")):
        res.append(wrapped_m3u(str(child)))
    return {"directory": {"dirname": dirnam, "contents": res}}


# print(json.dumps(res))
# Caveats:

#    This parses common M3U/M3U8 channel playlists, not every advanced HLS .m3u8 directive.
#    If your files use exotic #EXTINF attribute syntax, the metadata dict helps, but the title can be approximate.
#    If you need stricter parsing, you can use the mutagen/m3u8 ecosystem for HLS, depending on whether the file is truly M3U or HLS.

root = tk.Tk()
root.title("Show M3U")

root.columnconfigure(0, weight=1)
root.rowconfigure(0, weight=1)

tk.Grid.rowconfigure(root, 0, weight=1)
tk.Grid.columnconfigure(root, 0, weight=1)

pane = ttk.PanedWindow(root, orient=tk.VERTICAL)
pane.grid(row=0, column=0, sticky=N+S+E+W)
pane.grid_columnconfigure(0, weight=1)
pane.grid_columnconfigure(1, weight=1)
pane.grid_columnconfigure(2, weight=1)
pane.grid_rowconfigure(0, weight=1)
pane.grid_rowconfigure(1, weight=1)
pane.grid_rowconfigure(2, weight=1)

searchframe = ttk.Frame(pane)
searchframe.grid(row=0, column=0, sticky=N+S+E+W)
searchframe.grid_columnconfigure(1, weight=1)
label = ttk.Label(searchframe, text='Enter regular expression, blank to reset:')
label.grid(column=0, row=0, sticky=N+S+E+W)
searchterm = ttk.Entry(searchframe)
searchterm.grid(column=1, row=0, sticky=E+W)
searchbutton = ttk.Button(searchframe, text='Search/Reset')
searchbutton.grid(column=2, row=0, sticky=N+S+E+W)
undosearchbutton = ttk.Button(searchframe, text='Undo Search')
undosearchbutton.grid(column=3, row=0, sticky=N+S+E+W)

treeframe = ttk.Frame(pane)
treeframe.grid(row=1, column=0, sticky=N+S+E+W)
treeframe.grid_columnconfigure(0, weight=1)
treeframe.grid_rowconfigure(0, weight=1)

treeview = ttk.Treeview(treeframe, columns=('text', 'meta'), displaycolumns='', show='tree')
treeview.grid(column=0, row=0, sticky=N+S+E+W)

scrollbar = ttk.Scrollbar(treeframe)
scrollbar.grid(column=1, row=0, sticky=N+S)

treeview['yscrollcommand'] = scrollbar.set
scrollbar.config(command=treeview.yview)

procs = ttk.Treeview(root, columns=('args'), height=2)
# procs.insert('', 'end', text='mpv', values=('running'))

pane.add(searchframe, weight=0)
pane.add(treeframe, weight=6)
pane.add(procs, weight=0)

procdct = {}

COMMAND="mpv"
REFERRER="--referrer={}"
USER_AGENT="--user-agent={}"
ARGS="--force-window=yes"
SOURCE="{}"


def checker():
    dead = []
    for id in list(procdct):
        proc = procdct[id]
        if proc.poll() is not None: # If process is dead
            procs.delete(id)
            dead.append(id)
    for id in dead:
        procdct.pop(id, None)
    if len(list(procdct)) > 0:
        root.after(1000, checker) # Run this function every second, but don't block event loop


def addPlaylist(root, res):
    for ent in res:
        if "file" in ent:
            if ent["file"]["type"] == "single":
                txt = ent["file"]["filename"]
                if ent["file"]["title"]:
                    txt = ent["file"]["title"]
                nroot = treeview.insert(root, "end", text=txt, values=[txt, "{}"])
                for val in ent["file"]["contents"]:
                    txt = val["title"]
                    if not txt:
                        txt = val["url"]
                    meta = json.dumps({"url": val["url"], "meta": val["metadata"]})
                    treeview.insert(nroot, "end", text=txt, values=[txt, meta])
            else:
                txt = ent["file"]["filename"]
                nroot = treeview.insert(root, "end", text=txt, values=[txt, "{}"])
                for plst in ent["file"]["contents"]:
                    txt = plst["title"]
                    nnroot = treeview.insert(nroot, "end", text=txt, values=[txt, "{}"])
                    for val in plst["entries"]:
                        txt = val["title"]
                        if not txt:
                            txt = val["url"]
                        meta = json.dumps({"url": val["url"], "meta": val["metadata"]})
                        treeview.insert(nnroot, "end", text=txt, values=[txt, meta])
        if "directory" in ent:
            txt = ent["directory"]["dirname"]
            nroot = treeview.insert(root, "end", text=txt, values=[txt, "{}"])
            addPlaylist(nroot, ent["directory"]["contents"])


def addLocation(pnam):
    path = Path(pnam)
    if path.is_dir():
        addPlaylist("", [m3us_in_dir(pnam)])
    else:
        addPlaylist("", [wrapped_m3u(pnam)])


def printValue(id):
    if treeview.item(id, "values"):
        (text, meta) = treeview.item(id, "values")
        print(meta)
        mobj = json.loads(meta)
        if mobj:
            print("URL: {}".format(mobj["url"]))
            print("Meta: {}".format(mobj["meta"]))
            cmeta = mobj["meta"]
            proc = None
            if ('http-user-agent' in cmeta) and ('http-referrer' in cmeta):
                proc = subprocess.Popen([COMMAND, ARGS, REFERRER.format(cmeta["http-referrer"]), USER_AGENT.format(cmeta["http-user-agent"]), SOURCE.format(mobj["url"])])
            elif ('http-referrer' in cmeta):
                proc = subprocess.Popen([COMMAND, ARGS, REFERRER.format(cmeta["http-referrer"]), SOURCE.format(mobj["url"])])
            elif ('http-user-agent' in cmeta):
                proc = subprocess.Popen([COMMAND, ARGS, USER_AGENT.format(cmeta["http-user-agent"]), SOURCE.format(mobj["url"])])
            else:
                proc = subprocess.Popen([COMMAND, ARGS, SOURCE.format(mobj["url"])])
            ref = procs.insert('', 'end', text=COMMAND, values=(mobj["url"]))
            procdct[ref] = proc
            root.after(1000, checker)


def itemClicked(event):
    id = treeview.identify_row(event.y)
    printValue(id)


def itemKeypress(event):
    id = treeview.focus()
    printValue(id)


def procClicked(event):
    id = procs.identify_row(event.y)
    if id in procdct:
        proc = procdct[id]
        proc.kill()
        procs.delete(id)
        procdct.pop(id, None)


def procKeypress(event):
    id = procs.focus()
    if id in procdct:
        proc = procdct[id]
        proc.kill()
        procs.delete(id)
        procdct.pop(id, None)


treeview.bind("<Button-1>", itemClicked)
treeview.bind("<Key-Return>", itemKeypress)

procs.bind("<Button-1>", procClicked)
procs.bind("<Key-Return>", procKeypress)


orig = []
curr = []


def dumpTreeview(root):
    res = []
    for iid in treeview.get_children(root):
        item = treeview.item(iid)
        (text, meta) = item["values"]
        mobj = json.loads(meta)
        if not mobj:
            val = {"type": "container", "text": item["text"], "contents": []}
            val["contents"] = dumpTreeview(iid)
            res.append(val)
        else:
            res.append({"type": "stream", "text": item["text"], "values": [text, meta]})
    return res


def loadTreeview(root, vals):
    for item in vals:
        if item["type"] == "stream":
            (text, meta) = item["values"]
            treeview.insert(root, "end", text=item["text"], values=[text, meta])
        elif item["contents"]:
            nroot = treeview.insert(root, "end", text=item["text"], values=[item["text"], "{}"])
            loadTreeview(nroot, item["contents"])


def openFile():
    fnams = filedialog.askopenfilename(multiple=True, filetypes=[("M3U", "*.m3u")])
    if fnams:
        for fnam in fnams:
            addLocation(fnam)


def findConfigureFile():
    path = None
    if 'APPDATA' in os.environ:
        path = Path(os.environ['APPDATA'], 'show_m3u.ini')
    elif 'XDG_CONFIG_HOME' in os.environ:
        path = Path(os.environ['XDG_CONFIG_HOME'], 'show_m3u.ini')
    elif 'HOME' in os.environ:
        path = Path(os.environ['HOME'], '.show_m3urc')
    else:
        return None
    if path.is_file():
        return path
    else:
        return None


def useConfigureFile(fname):
    global COMMAND, REFERRER, ARGS, SOURCE, orig
    config = ConfigParser(allow_no_value=True,delimiters=('=',))
    config.optionxform = str # Preserve case in filenames
    config.read_file(open(fname))
    if 'vars' in config.sections():
        if 'command' in list(config['vars']):
            COMMAND = config['vars']['command']
        if 'referrer' in list(config['vars']):
            REFERRER = config['vars']['referrer']
        if 'args' in list(config['vars']):
            ARGS = config['vars']['args']
        if 'source' in list(config['vars']):
            SOURCE = config['vars']['source']
    if 'files' in config.sections():
        for fn in list(config['files']):
            addLocation(fn)
        orig = dumpTreeview("")


def reloadConfigure():
    for item in treeview.get_children():
        treeview.delete(item)
    path = findConfigureFile()
    if path:
        useConfigureFile(path)


def recSearch(term, cont):
    res = []
    for item in cont:
        if item["type"] == "stream":
            if re.search(term, item["text"]):
                res.append(item)
        else:
            val = {"type": "container", "text": item["text"], "contents": []}
            retval = recSearch(term, item["contents"])
            if retval:
                val["contents"] = retval
                res.append(val)
    return res


def search(term):
    global curr
    curr = dumpTreeview("")
    new = recSearch(term, curr)
    for item in treeview.get_children():
        treeview.delete(item)
    loadTreeview("", new)



def doSearch(event):
    global curr
    term = searchterm.get()
    if re.match("^\\s+$", term) or (len(term) == 0):
        if curr:
            for item in treeview.get_children():
                treeview.delete(item)
            loadTreeview("", curr)
        else:
            reloadConfigure()
    else:
        search(term)


def undoSearch(event):
    global orig
    if orig:
        for item in treeview.get_children():
            treeview.delete(item)
        loadTreeview("", orig)


undosearchbutton.bind("<Button-1>", undoSearch)
searchbutton.bind("<Button-1>", doSearch)
searchterm.bind("<Key-Return>", doSearch)


menubar = tk.Menu(root)
filemenu = tk.Menu(menubar, tearoff=0)
filemenu.add_command(label="Open", command=openFile)
filemenu.add_separator()
filemenu.add_command(label="Reload Configure", command=reloadConfigure)
filemenu.add_separator()
filemenu.add_command(label="Exit", command=root.quit)
menubar.add_cascade(label="File", menu=filemenu)
root.config(menu=menubar)

parser = argparse.ArgumentParser(description='Play M3U File From GUI')

parser.add_argument('-i', '--input', metavar='INFILE', type=str, nargs='+', default='', help='Specify INFILE as M3U input file or files')
parser.add_argument('-l', '--list', metavar='INFILE', type=str, nargs=1, default='', help='Specify INFILE as list of M3U files')
parser.add_argument('-c', '--command', metavar='COMMAND', type=str, nargs=1, default='', help='Specify the program name to use to play the media')
parser.add_argument('-a', '--args', metavar='ARGS', type=str, nargs=1, default='', help='Specify the other arguments needed, as one string')
parser.add_argument('-r', '--referrer', metavar='REFERRER', type=str, nargs=1, default='', help='Specify how to get the player to send the HTTP REFERER header, if needed, as Python format string')
parser.add_argument('-u', '--user-agent', metavar='USER_AGENT', type=str, nargs=1, default='', help='Specify how to get the player to send the HTTP User-Agent header, if needed, as Python format string')
parser.add_argument('-s', '--source', metavar='SOURCE', type=str, nargs=1, default='', help='Specify how to pass the source into the player, as Python format string')
parser.add_argument('-C', '--configure', metavar='CONFIG_FILE', type=str, nargs=1, default='', help='Specify a configure file that can set options and contain a list of M3U files to load. Otherwise, the program looks for show_m3u.ini in XDG_CONFIG_HOME or APPDATA if set in environment, or .show_m3urc in HOME')

args = parser.parse_args()

if len(args.command) > 0:
    COMMAND = args.command[0]
if len(args.args) > 0:
    ARGS = args.args[0]
if len(args.referrer) > 0:
    REFERRER = args.referrer[0]
if len(args.user_agent) > 0:
    USER_AGENT = args.user_agent[0]
if len(args.source) > 0:
    SOURCE = args.source[0]

if len(args.input) > 0:
    for fnam in args.input:
        addLocation(fnam)
if len(args.list) > 0:
    with open(args.list[0], 'r') as inf:
        for ln in inf:
            addLocation(ln.rstrip())
if len(args.configure) > 0:
    useConfigureFile(args.configure[0])
else:
    conf = findConfigureFile()
    if conf:
        useConfigureFile(conf)


checker()
root.mainloop()
