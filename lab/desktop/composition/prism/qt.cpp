#include <QApplication>
#include <QOpenGLWidget>
#include <QSurfaceFormat>

extern "C" void paint_prism();
class Prism : public QOpenGLWidget {
    void paintGL() override { paint_prism(); }
};

int main(int argc, char **argv) {
    QSurfaceFormat fmt;
    fmt.setVersion(3, 3);
    fmt.setProfile(QSurfaceFormat::CoreProfile);
    QSurfaceFormat::setDefaultFormat(fmt);
    QApplication app(argc, argv);
    Prism window;
    window.setWindowFlag(Qt::FramelessWindowHint);
    window.setGeometry(0, 0, 1120, 448);
    window.show();
    return app.exec();
}
