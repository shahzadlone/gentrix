import java.awt.*;
import java.awt.event.KeyEvent;
import java.awt.event.WindowAdapter;
import java.awt.event.WindowEvent;
import java.util.ArrayList;
import java.util.List;
import javax.swing.*;

public final class Gentrix {
    private static final Color SURFACE = new Color(0x0d1110), PANEL = new Color(0x161c1a),
        WHITE = new Color(0xedf6f1), MUTED = new Color(0x9eb2a9), RULE = new Color(0x304039),
        SELECTION = new Color(0x25322d), SOURCE = new Color(0x45e594), IRIS = new Color(0xbc92ff),
        OFF = new Color(0x52615b);
    private static final Font BODY = new Font("DejaVu Sans", Font.PLAIN, 15),
        BOLD = BODY.deriveFont(Font.BOLD), SMALL = BODY.deriveFont(12f),
        CAPTION = SMALL.deriveFont(Font.BOLD), MONO = new Font("DejaVu Sans Mono", Font.PLAIN, 16);

    private final JPanel root = new JPanel(null);
    private final List<JComponent> ink = new ArrayList<>(), solid = new ArrayList<>();
    private final JPanel mapLeft, mapRight, terminal, gents, shelf, divider, marker, playhead;
    private final JLabel parent, ratio, cursor;
    private final JButton theme, inbox, park;
    private final Agent[] agents;
    private Color accent = SOURCE;
    private boolean wide, attention, parked;
    private int selected, index;

    private static JPanel box(JPanel parent, int x, int y, int width, int height, Color color) {
        JPanel box = new JPanel(null);
        box.setBackground(color);
        box.setBounds(x, y, width, height);
        parent.add(box);
        return box;
    }

    private static JLabel label(JPanel parent, String text, int x, int y, int width, int height,
                                Font font, Color color) {
        JLabel label = new JLabel(text);
        label.setFont(font);
        label.setForeground(color);
        label.setBounds(x, y, width, height);
        parent.add(label);
        return label;
    }

    private static JButton button(JPanel parent, String text, int x, int y, int width, int height,
                                  Runnable action) {
        JButton button = new JButton(text);
        button.setBounds(x, y, width, height);
        button.setFont(BOLD.deriveFont(14f));
        button.setContentAreaFilled(false);
        button.setOpaque(true);
        button.setBackground(SELECTION);
        button.setForeground(WHITE);
        button.setCursor(Cursor.getPredefinedCursor(Cursor.HAND_CURSOR));
        button.setBorder(BorderFactory.createLineBorder(RULE));
        button.addActionListener(e -> action.run());
        parent.add(button);
        return button;
    }

    private static final class Agent {
        private final JPanel row, bar;
        private final JLabel title, detail;
        private final String name, message;

        Agent(JPanel side, String name, String message) {
            this.name = name;
            this.message = message;
            row = box(side, 0, 0, 188, 66, PANEL);
            bar = box(row, 0, 0, 3, 66, PANEL);
            title = label(row, name, 16, 0, 154, 40, BOLD, WHITE);
            detail = label(row, "Gents · Gentrix", 12, 33, 168, 24, SMALL, MUTED);
        }

        void arrange(boolean attention, int i) {
            if (attention) {
                row.setBounds(16, 357 + i * 66, 188, 66);
                title.setBounds(12, 9, 168, 24);
            } else {
                row.setBounds(30, 397 + i * 40, 174, 40);
                title.setBounds(16, 0, 154, 40);
            }
            title.setText(attention ? message : name);
            detail.setVisible(attention);
        }

        void highlight(boolean active, Color accent) {
            row.setBackground(active ? SELECTION : PANEL);
            bar.setBackground(active ? accent : PANEL);
            title.setForeground(active ? accent : WHITE);
        }
    }

    private JPanel panel(String title) {
        JPanel pane = box(root, 244, 96, 732, 425, PANEL);
        pane.setBorder(BorderFactory.createLineBorder(RULE));
        label(pane, title, 20, 1, 180, 60, BOLD.deriveFont(18f), WHITE);
        box(pane, 1, 61, 730, 1, RULE);
        return pane;
    }

    private void message(JPanel pane, String tag, String title, String body) {
        ink.add(label(pane, tag, 20, 91, 180, 20, CAPTION, SOURCE));
        label(pane, title, 20, 126, 190, 22, BOLD, WHITE);
        label(pane, body, 20, 159, 400, 22, BODY, MUTED);
    }

    private Gentrix() {
        root.setPreferredSize(new Dimension(1000, 640));
        root.setBackground(SURFACE);
        JPanel side = box(root, 0, 0, 220, 640, PANEL);
        box(side, 219, 0, 1, 640, RULE);
        box(side, 0, 71, 219, 1, RULE);
        box(root, 220, 71, 780, 1, RULE);
        solid.add(box(side, 24, 34, 5, 14, SOURCE));
        solid.add(box(side, 33, 24, 5, 24, SOURCE));
        solid.add(box(side, 42, 29, 5, 19, SOURCE));
        label(side, "Gentrix", 59, 0, 150, 72, BOLD.deriveFont(23f), WHITE);
        label(side, "SPACES", 24, 94, 150, 20, CAPTION, MUTED);
        label(side, "Laptop", 24, 122, 150, 36, BODY, MUTED);
        JPanel current = box(side, 16, 158, 188, 40, SELECTION);
        solid.add(box(current, 0, 0, 3, 40, SOURCE));
        ink.add(label(current, "Gentrix", 26, 0, 150, 40, BOLD, SOURCE));
        label(side, "Studio", 24, 198, 150, 36, BODY, MUTED);
        label(side, "DefraDB", 42, 234, 150, 40, BODY, WHITE);
        box(side, 0, 283, 219, 1, RULE);
        label(side, "AGENTS", 24, 302, 90, 36, CAPTION, MUTED);
        inbox = button(side, "Inbox", 122, 302, 86, 36, this::toggleInbox);
        parent = label(side, "Gents", 24, 357, 160, 40, BOLD, WHITE);
        agents = new Agent[] {new Agent(side, "Codex", "Codex needs you"), new Agent(side, "OMP", "OMP ready")};

        mapLeft = box(root, 244, 21, 31, 30, SOURCE);
        mapRight = box(root, 278, 21, 30, 30, RULE);
        solid.add(mapLeft);
        ink.add(label(root, "Design", 336, 0, 84, 71, BOLD, SOURCE));
        label(root, "Review", 422, 0, 90, 71, BODY, MUTED);
        theme = button(root, "Source", 826, 15, 150, 42, this::toggleTheme);
        theme.setForeground(SURFACE);

        terminal = panel("Terminal");
        divider = box(root, 609, 96, 2, 425, RULE);
        gents = panel("Gents");
        shelf = panel("Parked tabs");
        for (int y : new int[] {84, 183})
            ink.add(label(terminal, "$", 20, y, 15, 33, MONO, SOURCE));
        label(terminal, "cargo test", 40, 84, 180, 33, MONO, WHITE);
        label(terminal, "running 32 tests", 20, 117, 220, 33, MONO, MUTED);
        ink.add(label(terminal, "32 passed", 20, 150, 180, 33, MONO.deriveFont(Font.BOLD), SOURCE));
        cursor = label(terminal, "_", 40, 183, 15, 33, MONO, SOURCE);
        ink.add(cursor);
        message(gents, "CODEX", "Review the change", "All checks passed.");
        message(shelf, "DESIGN", "Terminal  /  Gents", "Recover to restore both panes.");

        box(root, 220, 545, 780, 1, RULE);
        button(root, "Resize", 244, 572, 132, 42, () -> { wide = !wide; layout(); });
        ratio = label(root, "50:50", 376, 572, 78, 42, BODY.deriveFont(14f), MUTED);
        ratio.setHorizontalAlignment(SwingConstants.CENTER);
        park = button(root, "Park tab", 454, 572, 132, 42, () -> { parked = !parked; layout(); });
        playhead = box(root, 615, 582, 10, 20, SOURCE);
        solid.add(playhead);
        marker = box(root, 875, 574, 80, 36, SOURCE);
        root.setFocusable(true);
        KeyboardFocusManager.getCurrentKeyboardFocusManager().addKeyEventDispatcher(this::key);
        layout();
        arrangeAgents();
        applyTheme();
    }

    private boolean key(KeyEvent event) {
        if (event.getID() != KeyEvent.KEY_PRESSED || event.getModifiersEx() != 0) return false;
        switch (event.getKeyChar()) {
            case 'j' -> {
                selected ^= 1;
                highlight();
            }
            case 'k' -> {
                index = (index + 1) % 16;
                playhead.setLocation(615 + index * 14, 582);
            }
            default -> { return false; }
        }
        return true;
    }

    private void layout() {
        int split = wide ? 495 : 366, left = wide ? 41 : 31;
        mapLeft.setSize(left, 30);
        mapRight.setBounds(247 + left, 21, 61 - left, 30);
        ratio.setText(wide ? "68:32" : "50:50");
        park.setText(parked ? "Recover" : "Park tab");
        terminal.setBounds(244, 96, split - 8, 425);
        divider.setLocation(243 + split, 96);
        gents.setBounds(252 + split, 96, 724 - split, 425);
        terminal.setVisible(!parked);
        gents.setVisible(!parked);
        divider.setVisible(!parked);
        shelf.setVisible(parked);
    }

    private void toggleInbox() {
        attention = !attention;
        arrangeAgents();
    }

    private void arrangeAgents() {
        parent.setVisible(!attention);
        inbox.setForeground(attention ? SURFACE : WHITE);
        inbox.setBackground(attention ? accent : SELECTION);
        for (int i = 0; i < agents.length; i++) agents[i].arrange(attention, i);
    }

    private void toggleTheme() {
        accent = accent == SOURCE ? IRIS : SOURCE;
        applyTheme();
    }

    private void applyTheme() {
        theme.setText(accent == SOURCE ? "Source" : "Iris");
        theme.setBackground(accent);
        if (attention) inbox.setBackground(accent);
        for (JComponent label : ink) label.setForeground(accent);
        for (JComponent block : solid) block.setBackground(accent);
        highlight();
    }

    private void highlight() {
        for (int i = 0; i < agents.length; i++) agents[i].highlight(i == selected, accent);
        cursor.setLocation(40 + 30 * selected, 183);
        marker.setBackground(selected == 0 ? accent : OFF);
    }

    public static void main(String[] args) {
        SwingUtilities.invokeLater(() -> {
            JFrame window = new JFrame("Gentrix Lab");
            window.setUndecorated(true);
            window.setResizable(false);
            window.setDefaultCloseOperation(WindowConstants.EXIT_ON_CLOSE);
            Gentrix desk = new Gentrix();
            window.setContentPane(desk.root);
            // The measurement seat grants X11 focus; there is no window manager.
            window.setAutoRequestFocus(false);
            window.addWindowFocusListener(new WindowAdapter() {
                @Override public void windowGainedFocus(WindowEvent event) {
                    desk.root.requestFocusInWindow();
                }
            });
            window.pack();
            window.setVisible(true);
        });
    }
}
