// Loaded inside a fresh X11 + mount + network namespace, never a desktop display.
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/extensions/XTest.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static Display *d;
static Window pane;

int locate(void) {
    d = XOpenDisplay(":813");
    if (!d) abort();
    Window root, parent, *children;
    unsigned count;
    if (!XQueryTree(d, DefaultRootWindow(d), &root, &parent, &children, &count)) abort();
    for (unsigned i=0; i<count; i++) {
        XWindowAttributes a;
        if (XGetWindowAttributes(d, children[i], &a) && a.map_state == IsViewable && a.width >= 400) {
            pane = children[i];
            break;
        }
    }
    XFree(children);
    if (!pane) { XCloseDisplay(d); return 0; }
    XSetInputFocus(d, pane, RevertToParent, CurrentTime);
    XSync(d, False);
    return 1;
}

void reshape(int width, int height) {
    XResizeWindow(d, pane, width, height);
    XSync(d, False);
}

void press(void) {
    int x, y;
    Window child;
    XTranslateCoordinates(d, pane, DefaultRootWindow(d), 131, 156, &x, &y, &child);
    XTestFakeMotionEvent(d, 0, x, y, CurrentTime);
    XTestFakeButtonEvent(d, 1, True, CurrentTime);
    XTestFakeButtonEvent(d, 1, False, CurrentTime);
    XSync(d, False);
}

void sample(int *v) {
    XWindowAttributes a;
    if (!XGetWindowAttributes(d, pane, &a)) abort();
    XImage *im = XGetImage(d, pane, 0, 0, a.width, a.height, AllPlanes, ZPixmap);
    if (!im || im->red_mask != 0xff0000 || im->green_mask != 0xff00 || im->blue_mask != 0xff) abort();
    v[0] = a.width;
    v[1] = a.height;
    for (int y=0; y<a.height; y++) for (int x=0; x<a.width; x++) {
        unsigned c = XGetPixel(im, x, y);
        int r=(c>>16)&255, g=(c>>8)&255, b=c&255;
        // Sample color families: Vulkan color management shifts pure cyan to #75fbfd.
        if (r>200 && g<140 && b>200) v[2]++;
        if (r<140 && g>200 && b>200) v[3]++;
        if (r>200 && g<140 && b<140) v[4]++;
        if (r<140 && g>200 && b<140) v[5]++;
        if (r>200 && g>200 && b>200) v[6]++;
    }
    XDestroyImage(im);
}

void finish(void) { XCloseDisplay(d); }
