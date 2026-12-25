import javax.swing.JComponent;
import javax.swing.JFrame;
import javax.swing.SwingUtilities;
import java.awt.*;
import java.awt.event.KeyEvent;
import java.awt.event.MouseAdapter;
import java.awt.event.MouseEvent;
import java.awt.event.WindowAdapter;
import java.awt.event.WindowEvent;
import java.awt.image.BufferedImage;
import java.awt.image.DataBufferByte;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

public final class Desk extends JComponent {
    private static final int RAIL = 224, WORKSPACE = 1120, PANE_HEIGHT = 448;
    private static final Color PAPER = new Color(0x0c1512), HEADER = new Color(0x101b17),
        PANE = new Color(0x101916), TERMINAL = new Color(0x080e0c), EDGE = new Color(0x284035),
        MINT = new Color(0x41e58c), BLUE = new Color(0x76b7ff), INK = new Color(0xdbe8e1),
        MUTED = new Color(0x98b5a7);
    private static final Font BODY = new Font("DejaVu Sans", Font.PLAIN, 15), SMALL = BODY.deriveFont(14f),
        CAPTION = BODY.deriveFont(Font.BOLD, 12f), SELECTED = BODY.deriveFont(Font.BOLD, 15f),
        BRAND = BODY.deriveFont(Font.BOLD, 22f), TITLE = BODY.deriveFont(Font.BOLD, 19f),
        HEADING = BODY.deriveFont(Font.BOLD, 17f), CONSOLE = BODY.deriveFont(Font.BOLD, 16f),
        MONO = new Font("DejaVu Sans Mono", Font.PLAIN, 14);

    private static final class Frame {
        String[] fields;
        int split;
        final BufferedImage[] images = new BufferedImage[2];

        int width(int side) { return side == 0 ? split : WORKSPACE - split; }

        boolean read(InputStream in, ByteArrayOutputStream line) throws IOException {
            line.reset();
            for (int b; (b = in.read()) != '\n';) {
                if (b == -1) return false;
                line.write(b);
            }
            fields = line.toString(StandardCharsets.UTF_8).split("\t", -1);
            split = Integer.parseInt(fields[1]);
            int flags = Integer.parseInt(fields[45]);
            for (int side = 0; side < 2; side++) {
                if ((flags & (1 << side)) == 0) {
                    images[side] = null;
                    continue;
                }
                int w = width(side);
                if (images[side] == null || images[side].getWidth() != w)
                    images[side] = new BufferedImage(w, PANE_HEIGHT, BufferedImage.TYPE_4BYTE_ABGR_PRE);
                // The wire pixels are opaque, so we can read directly into the
                // display raster and reverse RGBA to premultiplied ABGR in place.
                byte[] data = ((DataBufferByte) images[side].getRaster().getDataBuffer()).getData();
                if (in.readNBytes(data, 0, data.length) != data.length) return false;
                for (int i = 0; i < data.length; i += 4) {
                    byte r = data[i], g = data[i+1];
                    data[i] = data[i+3];
                    data[i+1] = data[i+2];
                    data[i+2] = g;
                    data[i+3] = r;
                }
            }
            return true;
        }
    }

    private final JFrame window = new JFrame("Gentrix · Swing");
    private Frame frame;

    private Desk() {
        window.setUndecorated(true);
        window.setResizable(false);
        window.setBounds(0, 0, 1344, 900);
        window.setContentPane(this);
        setOpaque(true);
        setFocusable(true);
        // As in the wide presenter the host grants X11 focus. Don't show the
        // timing marker before AWT has started routing keys to this window.
        window.setAutoRequestFocus(false);
        setVisible(false);
        window.addWindowFocusListener(new WindowAdapter() {
            @Override public void windowGainedFocus(WindowEvent event) {
                setVisible(true);
                requestFocusInWindow();
            }
        });
        KeyboardFocusManager.getCurrentKeyboardFocusManager().addKeyEventDispatcher(Desk::key);
        addMouseListener(new MouseAdapter() {
            @Override public void mousePressed(MouseEvent event) {
                if (SwingUtilities.isLeftMouseButton(event)) {
                    System.out.println("click " + event.getX() + " " + event.getY());
                }
            }
        });
    }

    private static boolean key(KeyEvent event) {
        if (event.getID() != KeyEvent.KEY_PRESSED) return false;
        int code = event.getKeyCode();
        String command;
        if (code >= KeyEvent.VK_A && code <= KeyEvent.VK_Z) {
            command = Character.toString('a' + code - KeyEvent.VK_A);
        } else if (code >= KeyEvent.VK_1 && code <= KeyEvent.VK_4) {
            command = Character.toString('1' + code - KeyEvent.VK_1);
        } else command = switch (code) {
            case KeyEvent.VK_TAB -> "tab";
            case KeyEvent.VK_LEFT -> "left";
            case KeyEvent.VK_RIGHT -> "right";
            case KeyEvent.VK_UP -> "up";
            case KeyEvent.VK_DOWN -> "down";
            case KeyEvent.VK_F8 -> "f8";
            case KeyEvent.VK_F9 -> "f9";
            case KeyEvent.VK_BACK_SPACE -> "backspace";
            case KeyEvent.VK_ENTER -> "enter";
            case KeyEvent.VK_SPACE -> "space";
            default -> null;
        };
        if (command == null) return false;
        System.out.println(command);
        System.out.flush();
        return true;
    }

    private static void label(Graphics g, Font font, int x, int y, Color color, String text) {
        g.setFont(font);
        g.setColor(color);
        g.drawString(text, x, y);
    }

    private void pane(Graphics graphics, int side) {
        int x = RAIL + (side == 0 ? 0 : frame.split), w = frame.width(side);
        if (frame.images[side] != null) {
            graphics.drawImage(frame.images[side], x, 60, null);
            return;
        }
        Graphics g = graphics.create(x, 60, w, PANE_HEIGHT);
        g.setColor(side == 0 ? PANE : PAPER);
        g.fillRect(0, 0, w, PANE_HEIGHT);
        g.setColor(MINT);
        g.fillRect(0, 0, w, 3);
        g.setColor(EDGE);
        if (side == 1) g.fillRect(0, 0, 1, PANE_HEIGHT);
        else if (frame.images[1] != null) g.fillRect(w-1, 0, 1, PANE_HEIGHT);
        g.clipRect(0, 3, w-8, PANE_HEIGHT-3);
        int title = side == 0 ? 8 : 19;
        label(g, HEADING, 16, 37, MINT, frame.fields[title]);
        for (int i = 0; i < 10; i++)
            label(g, BODY, 16, 80+37*i, i == 0 || i == 5 ? MINT : INK, frame.fields[title+1+i]);
        g.dispose();
    }

    @Override protected void paintComponent(Graphics graphics) {
        Graphics2D g = (Graphics2D) graphics.create();
        g.setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING, RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
        String[] f = frame.fields;
        g.setColor(PAPER);
        g.fillRect(0, 0, RAIL, 900);
        Graphics rail = g.create(0, 0, RAIL-8, 900);
        label(rail, BRAND, 20, 39, MINT, "Gentrix");
        label(rail, CAPTION, 20, 99, MUTED, "SPACES");
        label(rail, BODY, 20, 133, INK, "Laptop");
        rail.setColor(MINT);
        rail.fillRoundRect(14, 149, 196, 38, 12, 12);
        label(rail, SELECTED, 36, 173, PAPER, "Ridgeline");
        label(rail, CAPTION, 20, 238, MUTED, "AGENTS");
        for (int i = 0; i < 4; i++) label(rail, SMALL, 20, 274+40*i, INK, f[4+i]);
        label(rail, SMALL, 20, 874, MUTED, "F9   Rebind");
        rail.dispose();
        g.setColor(EDGE);
        g.fillRect(RAIL-1, 0, 1, 900);

        g.setColor(HEADER);
        g.fillRect(RAIL, 0, WORKSPACE, 60);
        Graphics title = g.create(244, 0, 540, 60);
        label(title, TITLE, 0, 36, INK, f[2]);
        title.dispose();
        Graphics status = g.create(800, 0, 488, 60);
        label(status, BODY, 0, 35, MUTED, f[3]);
        status.dispose();
        g.setColor(f[0].equals("1") ? MINT : BLUE);
        g.fillRect(1304, 16, 24, 24);
        pane(g, 0);
        pane(g, 1);

        g.setColor(TERMINAL);
        g.fillRect(RAIL, 508, WORKSPACE, 392);
        g.clipRect(RAIL, 508, WORKSPACE-8, 392);
        label(g, CONSOLE, 244, 536, MINT, f[30]);
        for (int i = 0; i < 14; i++) label(g, MONO, 244, 564+21*i, INK, f[31+i]);
        g.setColor(EDGE);
        g.fillRect(RAIL, 857, WORKSPACE-8, 1);
        label(g, SMALL, 244, 883, MUTED, "1/2  Session      3/4  Vim / Codex      Enter  View      ← →  Resize      F8  Park");
        g.dispose();
    }

    private void present(Frame next) {
        frame = next;
        if (!window.isVisible()) window.setVisible(true);
        paintImmediately(0, 0, getWidth(), getHeight());
        Toolkit.getDefaultToolkit().sync();
    }

    public static void main(String[] args) throws Exception {
        Desk[] ui = new Desk[1];
        SwingUtilities.invokeAndWait(() -> ui[0] = new Desk());
        try {
            // The synchronous EDT handoff retires the previous raster before
            // the input thread reuses it, even if Swing coalesces repaints.
            Frame[] buffers = {new Frame(), new Frame()};
            var line = new ByteArrayOutputStream(4096);
            for (int i = 0; ; i ^= 1) {
                Frame next = buffers[i];
                if (!next.read(System.in, line)) break;
                SwingUtilities.invokeAndWait(() -> ui[0].present(next));
            }
        } finally {
            SwingUtilities.invokeAndWait(ui[0].window::dispose);
        }
        System.exit(0);
    }
}
