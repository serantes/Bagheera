// Standalone test; set BUILD_DIR to a private build directory:
// cmake -S src/bagheerasearch/tools/baloo_wrapper -B "$BUILD_DIR" \
//   -DCMAKE_CXX_FLAGS="-fsanitize=thread -g -O1" \
//   -DCMAKE_SHARED_LINKER_FLAGS="-fsanitize=thread"
// cmake --build "$BUILD_DIR"
// c++ -std=c++17 -fsanitize=thread -g -O1 tests/baloo_wrapper_tsan.cpp \
//   -L"$BUILD_DIR" -Wl,-rpath,"$BUILD_DIR" -lbaloo_wrapper \
//   $(pkg-config --cflags --libs Qt6Core Qt6Gui) -o "$BUILD_DIR/probe"
// Run with isolated HOME and XDG directories, without the real session bus.
#include <QCoreApplication>
#include <QImage>
#include <QJsonDocument>
#include <QTemporaryDir>

#include <atomic>
#include <cstddef>
#include <string>
#include <thread>
#include <vector>

extern "C" const char* execute_baloo_query(const char*);
extern "C" const char* execute_baloo_query_raw(const char*, size_t*);
extern "C" const char* get_file_properties(const char*);

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    QTemporaryDir folder;
    if (!folder.isValid()) return 1;
    const QString path = folder.filePath("photo.png");
    QImage image(100, 200, QImage::Format_RGB32);
    image.fill(Qt::red);
    if (!image.save(path)) return 2;
    const std::string image_path = path.toStdString();
    std::atomic<int> ready{0}, errors{0};
    std::atomic<bool> go{false};
    std::vector<std::thread> threads;
    for (int i = 0; i < 4; ++i) {
        threads.emplace_back([&] {
            ++ready;
            while (!go.load()) std::this_thread::yield();
            std::string expected;
            for (int j = 0; j < 20; ++j) {
                const char* raw = execute_baloo_query("{\"limit\":1}");
                if (!raw || !QJsonDocument::fromJson(raw).isArray()) ++errors;
                // "id\0path\0" pairs: an even number of fields, each ended
                // by a NUL byte.
                size_t size = 0;
                const char* pairs = execute_baloo_query_raw("{\"limit\":1}", &size);
                if (!pairs) {
                    ++errors;
                } else {
                    size_t fields = 0;
                    for (size_t k = 0; k < size; ++k) fields += pairs[k] == '\0';
                    if (fields % 2 || (size && pairs[size - 1] != '\0')) ++errors;
                }
                const char* properties = get_file_properties(image_path.c_str());
                if (!properties || !*properties) {
                    ++errors;
                } else if (j == 0) {
                    expected = properties;
                } else if (properties != expected) {
                    ++errors;
                }
            }
        });
    }
    while (ready.load() != 4) std::this_thread::yield();
    go = true;
    for (auto& thread : threads) thread.join();
    return errors.load() ? 3 : 0;
}
