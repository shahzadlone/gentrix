import java.awt.*;
import java.awt.event.InputMethodEvent;
import java.awt.im.InputMethodRequests;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.text.AttributedCharacterIterator;
import javax.swing.*;
import javax.swing.event.DocumentEvent;
import javax.swing.event.DocumentListener;

public final class Compose extends JPanel implements DocumentListener {
    private static final Color MINT = new Color(0x41e58c);
    private static final Color INK = new Color(0xeaf8f4);
    private static final Color MUTED = new Color(0x99b7b4);
    private static final Font TITLE = new Font(Font.SANS_SERIF, Font.BOLD, 26);
    private static final Font LABEL = TITLE.deriveFont(17f);
    private static final Font DETAIL = TITLE.deriveFont(Font.PLAIN, 18f);
    private static final Font STATUS = TITLE.deriveFont(14f);
    // Replace and IME updates may remove and insert within a single edit. Wait
    // for Swing to finish composition bookkeeping, not the next EDT cycle.
    private final JTextField field = new JTextField() {
        @Override public void replaceSelection(String text) {
            nesting++;
            try { super.replaceSelection(text); }
            finally { nesting--; edited(); }
        }

        @Override protected void processInputMethodEvent(InputMethodEvent event) {
            nesting++;
            try { super.processInputMethodEvent(event); }
            finally { nesting--; edited(); }
        }
    };
    private final PrintWriter output = new PrintWriter(System.out, true, StandardCharsets.UTF_8);
    private final boolean reduce = "1".equals(System.getenv("GENTRIX_REDUCE"));
    private final Timer timer = new Timer(16, e -> tick());
    private String last = "";
    private int nesting;
    private long start;
    private double from, position, target;

    private Compose() {
        super(null);
        setPreferredSize(new Dimension(840, 420));
        setBackground(new Color(0x070d10));
        field.setBounds(90, 190, 660, 58);
        field.getAccessibleContext().setAccessibleName("Message");
        field.setOpaque(false);
        field.setBorder(BorderFactory.createEmptyBorder(0, 18, 0, 18));
        field.setForeground(INK);
        field.setCaretColor(MINT);
        field.setSelectedTextColor(INK);
        field.setSelectionColor(new Color(0x236252));
        field.setFont(DETAIL.deriveFont(20f));
        field.getDocument().addDocumentListener(this);
        add(field);
    }

    public void insertUpdate(DocumentEvent e) { edited(); }
    public void removeUpdate(DocumentEvent e) { edited(); }
    public void changedUpdate(DocumentEvent e) { edited(); }

    private void edited() {
        if (nesting != 0) return;
        InputMethodRequests input = field.getInputMethodRequests();
        int length = input.getCommittedTextLength();
        String text = "";
        if (length > 0) {
            AttributedCharacterIterator chars = input.getCommittedText(0, length, null);
            StringBuilder value = new StringBuilder(length);
            for (int i = 0; i < length; i++) value.append(chars.setIndex(i));
            text = value.toString();
        }
        if (text.equals(last)) return;
        last = text;
        output.println("EDIT:" + text);
        double next = text.isEmpty() ? 0 : 1;
        if (target == next) return;
        target = next;
        from = position;
        start = System.nanoTime();
        if (reduce) tick();
        else timer.start();
    }

    private void tick() {
        double t = reduce ? 1 : Math.min(1, (System.nanoTime() - start) / 450_000_000.0);
        position = from + (target - from) * t * t * (3 - 2 * t);
        if (t == 1) timer.stop();
        repaint(90, 290, 660, 46);
    }

    @Override protected void paintComponent(Graphics graphics) {
        super.paintComponent(graphics);
        Graphics2D g = (Graphics2D) graphics.create();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
        g.setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING, RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
        g.setColor(new Color(0, 0, 0, 24));
        for (int i = 12; i > 0; i -= 2)
            g.fillRoundRect(48-i, 57-i, 744+2*i, 324+2*i, 44+2*i, 44+2*i);
        g.setPaint(new GradientPaint(0, 48, new Color(0x132629), 0, 372, new Color(0x0d181d)));
        g.fillRoundRect(48, 48, 744, 324, 44, 44);
        g.setColor(new Color(0x31534e));
        g.drawRoundRect(48, 48, 744, 324, 44, 44);
        if (g.hitClip(90, 75, 661, 175)) paintHeader(g);
        g.setColor(new Color(0x293940));
        g.fillRoundRect(100, 309, 640, 6, 6, 6);
        int x = 110 + (int) Math.round(620 * position);
        g.setPaint(new RadialGradientPaint(x, 312, 20, new float[]{0, 1},
            new Color[]{new Color(65, 229, 140, 170), new Color(65, 229, 140, 0)}));
        g.fillOval(x-20, 292, 40, 40);
        g.setColor(MINT);
        g.fillOval(x-10, 302, 20, 20);
        g.dispose();
    }

    private static void paintHeader(Graphics2D g) {
        g.setFont(TITLE);
        g.setColor(INK);
        g.drawString("Gentrix", 90, 103);
        g.setFont(DETAIL);
        g.setColor(MUTED);
        g.drawString("/  Swing", 218, 102);
        g.setColor(new Color(0x183d34));
        g.fillRoundRect(652, 78, 98, 32, 32, 32);
        g.setColor(MINT);
        g.fillOval(668, 90, 8, 8);
        g.setFont(STATUS);
        g.drawString("Ready", 685, 99);
        g.setColor(new Color(0x284042));
        g.fillRect(90, 131, 660, 1);
        g.setColor(INK);
        g.setFont(LABEL);
        g.drawString("Message", 90, 173);
        g.setColor(new Color(0x081417));
        g.fillRoundRect(90, 190, 660, 58, 22, 22);
        g.setColor(new Color(0x498d79));
        g.drawRoundRect(90, 190, 660, 58, 22, 22);
    }

    public static void main(String[] args) {
        SwingUtilities.invokeLater(() -> {
            JFrame window = new JFrame("Gentrix / Swing");
            window.setUndecorated(true);
            window.setResizable(false);
            window.setContentPane(new Compose());
            window.pack();
            window.setVisible(true);
        });
    }
}
