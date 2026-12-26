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
#include <cstdio>
#ifdef Q_OS_WIN
#include <QTimer>
#include <qt_windows.h>
#else
#include <QSocketNotifier>
#include <unistd.h>
#endif

class Stage final : public Base {
#ifdef Q_OS_WIN
  QTimer source;
#else
  QSocketNotifier source{STDIN_FILENO, QSocketNotifier::Read};
#endif
  QImage front, back{1344, 900, QImage::Format_RGBA8888};
  qsizetype offset = 0;

  void readFrame() {
#ifdef Q_OS_WIN
    // An inherited pipe isn't a Winsock socket. Read only available binary bytes.
    auto input = GetStdHandle(STD_INPUT_HANDLE);
    DWORD count, available;
    if (!PeekNamedPipe(input, nullptr, 0, nullptr, &available, nullptr))
      return QCoreApplication::exit(
          GetLastError() == ERROR_BROKEN_PIPE && !offset ? 0 : 1);
    if (!available)
      return source.start(8);
    if (!ReadFile(input, back.bits() + offset,
                  qMin(available, DWORD(back.sizeInBytes() - offset)), &count,
                  nullptr) || !count)
      return QCoreApplication::exit(1);
    source.start(0);
#else
    auto count =
        ::read(STDIN_FILENO, back.bits() + offset, back.sizeInBytes() - offset);
    if (count < 0 && errno == EINTR)
      return;
    if (count <= 0)
      return QCoreApplication::exit(count < 0 || offset ? 1 : 0);
#endif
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
#ifdef Q_OS_WIN
    source.setSingleShot(true);
    connect(&source, &QTimer::timeout, this, &Stage::readFrame);
    source.start(0);
#else
    connect(&source, &QSocketNotifier::activated, this, &Stage::readFrame);
#endif
  }
};
int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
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
