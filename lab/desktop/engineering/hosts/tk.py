import tkinter as tk
from functools import partial
from events import SIZE, down, key, receive
from PIL import Image, ImageTk

root = tk.Tk()
root.title("Gentrix · Tk")
# Cocoa's override-redirect windows cannot become key windows.
if root.tk.call("tk", "windowingsystem") != "aqua":
    root.overrideredirect(True)
root.geometry("%dx%d+0+0" % SIZE)
root.bind("<Key>", lambda e: key(e.keysym, e.char))
root.bind("<ButtonPress-1>", lambda e: down(e.x, e.y))
image = ImageTk.PhotoImage("RGBA", size=SIZE)
label = tk.Label(root, image=image, borderwidth=0, highlightthickness=0, padx=0, pady=0)
label.pack()


def draw(frame):
    image.paste(Image.frombuffer("RGBA", SIZE, frame, "raw", "RGBA", 0, 1))


receive(partial(root.after, 0), draw, root.destroy)
root.mainloop()
