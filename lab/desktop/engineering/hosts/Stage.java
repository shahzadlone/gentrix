import java.awt.*;
import java.awt.event.*;
import java.awt.image.*;
import javax.swing.*;

public final class Stage extends JComponent {
  private static final int W = 1344, H = 900;
  private BufferedImage front;
  private final JFrame window = new JFrame("Gentrix · Swing");

  private void open() {
    window.setUndecorated(true);
    window.setDefaultCloseOperation(WindowConstants.EXIT_ON_CLOSE);
    window.setSize(W, H);
    window.setContentPane(this);
    setFocusable(true);
    setFocusTraversalKeysEnabled(false);
    addMouseListener(new MouseAdapter() {
      public void mousePressed(MouseEvent e) {
        if (SwingUtilities.isLeftMouseButton(e))
          System.out.println("click " + e.getX() + " " + e.getY());
      }
    });
    addKeyListener(new KeyAdapter() {
      public void keyPressed(KeyEvent e) {
        String key = switch (e.getKeyCode()) {
          case KeyEvent.VK_F8 -> "f8";
          case KeyEvent.VK_F9 -> "f9";
          case KeyEvent.VK_TAB -> "tab";
          case KeyEvent.VK_BACK_SPACE -> "backspace";
          case KeyEvent.VK_ENTER -> "enter";
          case KeyEvent.VK_LEFT -> "left";
          case KeyEvent.VK_RIGHT -> "right";
          case KeyEvent.VK_SPACE -> "space";
          default -> null;
        };
        if (key != null)
          System.out.println(key);
      }
      public void keyTyped(KeyEvent e) {
        char c = e.getKeyChar();
        if (c > 32 && c < 127)
          System.out.println("text " + c);
      }
    });
    window.setVisible(true);
    requestFocusInWindow();
  }
  protected void paintComponent(Graphics g) {
    if (front != null)
      g.drawImage(front, 0, 0, null);
  }
  public static void main(String[] args) throws Exception {
    Stage stage = new Stage();
    SwingUtilities.invokeAndWait(stage::open);
    BufferedImage[] slots = {
        new BufferedImage(W, H, BufferedImage.TYPE_4BYTE_ABGR_PRE),
        new BufferedImage(W, H, BufferedImage.TYPE_4BYTE_ABGR_PRE)};
    for (int i = 0;; i ^= 1) {
      BufferedImage frame = slots[i];
      byte[] px = ((DataBufferByte)frame.getRaster().getDataBuffer()).getData();
      if (System.in.readNBytes(px, 0, px.length) != px.length)
        break;
      for (int j = 0; j < px.length; j += 4) {
        byte r = px[j], g = px[j + 1];
        px[j] = px[j + 3];
        px[j + 1] = px[j + 2];
        px[j + 2] = g;
        px[j + 3] = r;
      }
      SwingUtilities.invokeAndWait(() -> {
        stage.front = frame;
        stage.repaint();
      });
    }
    SwingUtilities.invokeAndWait(stage.window::dispose);
  }
}
