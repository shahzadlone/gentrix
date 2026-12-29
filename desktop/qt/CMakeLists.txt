cmake_minimum_required(VERSION 3.22)
project(gentrix-qt LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_AUTOMOC ON)
find_package(Qt6 6.2 REQUIRED COMPONENTS Widgets Concurrent)
find_package(PkgConfig REQUIRED)
pkg_check_modules(PCRE2 REQUIRED IMPORTED_TARGET libpcre2-16)
find_package(Threads REQUIRED)

set(root "${CMAKE_CURRENT_SOURCE_DIR}/../..")
set(GENTRIX_DESKTOP_LIBRARY "${root}/target/debug/libgentrix_desktop.a" CACHE FILEPATH
    "Static library built separately with cargo build --locked -p gentrix-desktop")
add_library(gentrix-desktop STATIC IMPORTED)
set_target_properties(gentrix-desktop PROPERTIES IMPORTED_LOCATION "${GENTRIX_DESKTOP_LIBRARY}")
target_link_libraries(gentrix-desktop INTERFACE Threads::Threads ${CMAKE_DL_LIBS} m)

add_library(desk OBJECT activity.cpp arrange.cpp copy_mode.cpp desk.cpp end.cpp find.cpp grip.cpp history.cpp keys.cpp list_editor.cpp operations.cpp palette.cpp park.cpp pattern.cpp pointer.cpp profile.cpp profile_conflict.cpp profile_watch.cpp projects.cpp rearrange.cpp recovery.cpp rectangle.cpp search.cpp selection.cpp shelf.cpp shortcuts.cpp sizing.cpp spaces.cpp temporary.cpp terminal.cpp workspace.cpp)
target_link_libraries(desk PUBLIC Qt6::Widgets Qt6::Concurrent PkgConfig::PCRE2 gentrix-desktop)
qt_add_resources(desk weave PREFIX "/" BASE "${root}/design/marks"
                 FILES "${root}/design/marks/weave.png")
add_executable(gentrix-qt main.cpp)
target_link_libraries(gentrix-qt PRIVATE desk)

option(BUILD_TESTING "Build the live private-service Qt test" ON)
if(BUILD_TESTING)
    find_package(Qt6 6.2 REQUIRED COMPONENTS Test)
    add_executable(gentrix-qt-test live_test.cpp)
    target_link_libraries(gentrix-qt-test PRIVATE desk Qt6::Test)
endif()
