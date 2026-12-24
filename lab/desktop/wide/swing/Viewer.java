import javax.swing.*;
import java.awt.*;
import java.awt.event.KeyEvent;
import java.awt.event.WindowAdapter;
import java.awt.event.WindowEvent;
import java.awt.image.BufferedImage;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.HexFormat;

public final class Viewer {
    private static final Color PAPER = new Color(0x0c1411), MINT = new Color(0x41e58c), INK = new Color(0xdbe8e1);
    private final JFrame frame = new JFrame("Gentrix · Swing");
    private final JLabel[] labels = new JLabel[16];
    private final JLabel image = new JLabel();

    private void stripe(int i, int top, int height, Color background, Color foreground) {
        JLabel label = labels[i] = new JLabel();
        label.setBounds(0, top, 960, height);
        label.setFont(new Font("DejaVu Sans Mono", Font.PLAIN, 16));
        label.setBorder(BorderFactory.createEmptyBorder(0, 22, 0, 0));
        label.setOpaque(true);
        label.setBackground(background);
        label.setForeground(foreground);
        label.putClientProperty("html.disable", Boolean.TRUE);
        frame.add(label);
    }

    Viewer() {
        frame.setUndecorated(true);
        // The host grants focus explicitly; AWT's map-time request races it.
        frame.setAutoRequestFocus(false);
        frame.setSize(960, 644);
        frame.setLayout(null);
        image.setBounds(618, 122, 320, 400);
        // Row repaints must not erase the overlapping thumbnail.
        frame.getLayeredPane().add(image, JLayeredPane.PALETTE_LAYER);
        // X11 can map the peer before AWT has routed keyboard focus. Do not
        // advertise an actionable selection until this window can receive it.
        frame.getContentPane().setVisible(false);
        frame.getContentPane().setFocusable(true);
        frame.addWindowFocusListener(new WindowAdapter() {
            @Override public void windowGainedFocus(WindowEvent event) {
                frame.getContentPane().setVisible(true);
                frame.getContentPane().requestFocusInWindow();
            }
        });
        stripe(0, 0, 64, PAPER, new Color(0x55ed9d));
        stripe(1, 64, 42, new Color(0x17231e), new Color(0xabc8bb));
        stripe(2, 538, 54, new Color(0x1a201b), new Color(0xffd68a));
        for (int i = 0; i < 12; i++) stripe(3+i, 106+36*i, 36, PAPER, INK);
        stripe(15, 592, 52, PAPER, new Color(0x9ec6b2));
        KeyboardFocusManager.getCurrentKeyboardFocusManager().addKeyEventDispatcher(event -> {
            if (event.getID() != KeyEvent.KEY_PRESSED) return false;
            String action = switch (event.getKeyCode()) {
                case KeyEvent.VK_HOME -> "home";
                case KeyEvent.VK_END -> "end";
                case KeyEvent.VK_PAGE_UP -> "pageup";
                case KeyEvent.VK_PAGE_DOWN -> "pagedown";
                case KeyEvent.VK_UP -> "up";
                case KeyEvent.VK_DOWN -> "down";
                case KeyEvent.VK_ENTER -> "enter";
                case KeyEvent.VK_V, KeyEvent.VK_A, KeyEvent.VK_S, KeyEvent.VK_C -> String.valueOf(event.getKeyChar());
                default -> null;
            };
            if (action == null) return false;
            System.out.println(action);
            return true;
        });
    }

    private void show(String[] page, ImageIcon icon) {
        int selected = Integer.parseInt(page[0]);
        for (int i = 0; i < labels.length; i++) {
            JLabel label = labels[i];
            label.setText(i+1 < page.length ? page[i+1] : "↑↓  Select      PgUp / PgDn  Browse      V  Change view      Enter  Pin selection");
            if (i >= 3 && i < 15) {
                label.setBackground(i == selected+3 ? MINT : PAPER);
                label.setForeground(i == selected+3 ? new Color(0x08170e) : INK);
            }
        }
        image.setIcon(icon);
        if (!frame.isVisible()) frame.setVisible(true);
    }

    private static ImageIcon thumbnail(String[] fields) {
        if (fields.length < 18 || fields[17].isEmpty()) return null;
        byte[] bytes = HexFormat.of().parseHex(fields[17]);
        BufferedImage img = new BufferedImage(320, 400, BufferedImage.TYPE_INT_RGB);
        for (int i = 0; i < 320*400; i++) {
            img.setRGB(i%320, i/320, ((bytes[4*i]&255)<<16) | ((bytes[4*i+1]&255)<<8) | (bytes[4*i+2]&255));
        }
        return new ImageIcon(img);
    }

    public static void main(String[] args) throws Exception {
        Viewer[] ui = new Viewer[1];
        SwingUtilities.invokeAndWait(() -> ui[0] = new Viewer());
        try (var input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
            for (String line; (line = input.readLine()) != null;) {
                String[] fields = line.split("\t", -1);
                ImageIcon icon = thumbnail(fields);
                SwingUtilities.invokeAndWait(() -> ui[0].show(fields, icon));
            }
        } finally {
            SwingUtilities.invokeAndWait(ui[0].frame::dispose);
        }
    }
}
