#include <QGuiApplication>
#ifdef QUICK
#include <QQuickItem>
#include <QQuickWindow>
#include <QSGSimpleTextureNode>
using Base = QQuickItem;
#else
#include <QApplication>
#include <QWidget>
using Base = QWidget;
#endif
#include <QKeyEvent>
#include <QMouseEvent>
#include <QPainter>
#include <QSocketNotifier>
#include <cstdio>
#include <unistd.h>

class Stage final : public Base {
  QSocketNotifier source{STDIN_FILENO, QSocketNotifier::Read};
  QImage front, back{1344, 900, QImage::Format_RGBA8888};
  qsizetype offset = 0;

  void readFrame() {
    auto count =
        ::read(STDIN_FILENO, back.bits() + offset, back.sizeInBytes() - offset);
    if (count < 0 && errno == EINTR)
      return;
    if (count <= 0)
      return QCoreApplication::exit(count < 0 || offset ? 1 : 0);
    offset += count;
    if (offset == back.sizeInBytes()) {
      if (front.isNull())
        front = QImage(back.size(), back.format());
      front.swap(back);
      offset = 0;
      update();
    }
  }
#ifdef QUICK
  QSGNode *updatePaintNode(QSGNode *old, UpdatePaintNodeData *) override {
    if (front.isNull())
      return old;
    auto *node = old ? static_cast<QSGSimpleTextureNode *>(old)
                     : new QSGSimpleTextureNode;
    node->setTexture(
        window()->createTextureFromImage(front, QQuickWindow::TextureIsOpaque));
    node->setOwnsTexture(true);
    node->setRect(boundingRect());
    return node;
  }
#else
  void paintEvent(QPaintEvent *) override {
    QPainter(this).drawImage(0, 0, front);
  }
#endif
  void mousePressEvent(QMouseEvent *e) override {
    if (e->button() == Qt::LeftButton)
      std::printf("click %d %d\n", e->pos().x(), e->pos().y());
  }
  void keyPressEvent(QKeyEvent *e) override {
    switch (e->key()) {
    case Qt::Key_Tab:
      std::puts("tab");
      break;
    case Qt::Key_Left:
      std::puts("left");
      break;
    case Qt::Key_Right:
      std::puts("right");
      break;
    case Qt::Key_Return:
      std::puts("enter");
      break;
    case Qt::Key_Backspace:
      std::puts("backspace");
      break;
    case Qt::Key_F8:
      std::puts("f8");
      break;
    case Qt::Key_F9:
      std::puts("f9");
      break;
    case Qt::Key_Space:
      std::puts("space");
      break;
    default:
      if (e->text().size() == 1 && e->text()[0].isPrint())
        std::printf("text %s\n", qUtf8Printable(e->text()));
    }
  }

public:
#ifdef QUICK
  explicit Stage(QQuickWindow &window) : Base(window.contentItem()) {
    window.setTitle("Gentrix · Qt Quick");
    window.setFlags(Qt::FramelessWindowHint);
    window.setGeometry(0, 0, back.width(), back.height());
    setSize(back.size());
    setFlag(ItemHasContents);
    setAcceptedMouseButtons(Qt::LeftButton);
    forceActiveFocus();
#else
  Stage() : Base(nullptr, Qt::FramelessWindowHint) {
    setWindowTitle("Gentrix · Qt");
    setFixedSize(back.size());
    move(0, 0);
#endif
    connect(&source, &QSocketNotifier::activated, this, &Stage::readFrame);
  }
};
int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IOLBF, 0);
#ifdef QUICK
  QGuiApplication app(argc, argv);
  QQuickWindow window;
  Stage stage(window);
  window.show();
#else
  QApplication app(argc, argv);
  Stage stage;
  stage.show();
#endif
  return app.exec();
}
