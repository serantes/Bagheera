#include <Baloo/Query>
#include <Baloo/ResultIterator>
#include <KFileMetaData/ExtractorCollection>
#include <KFileMetaData/SimpleExtractionResult>
#include <KFileMetaData/PropertyInfo>
#include <QMimeDatabase>
#include <QString>
#include <QStringList>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>
#include <mutex>
#include <vector>
#include <string>

namespace {
std::mutex baloo_operation_mutex;
}

namespace {
// Build the Baloo query described by the JSON options of the wrappers.
Baloo::Query build_query(const char* options_json) {
    QJsonDocument doc = QJsonDocument::fromJson(options_json);
    QJsonObject options = doc.object();

    Baloo::Query q;

    if (options.contains("query")) {
        q.setSearchString(options["query"].toString());
    }
    if (options.contains("limit")) {
        q.setLimit(options["limit"].toInt());
    }
    if (options.contains("offset")) {
        q.setOffset(options["offset"].toInt());
    }
    if (options.contains("type")) {
        q.addType(options["type"].toString());
    }
    if (options.contains("directory")) {
        q.setIncludeFolder(options["directory"].toString());
    }
    if (options.contains("year")) {
        if (options.contains("month")) {
            if (options.contains("day")) {
                q.setDateFilter(options["year"].toInt(), options["month"].toInt(), options["day"].toInt());
            } else {
                q.setDateFilter(options["year"].toInt(), options["month"].toInt(), 0);
            }
        } else {
            q.setDateFilter(options["year"].toInt(), 0, 0);
        }
    }
    if (options.contains("sort")) {
        if (options["sort"].toString() == QStringLiteral("auto")) {
             q.setSortingOption(Baloo::Query::SortAuto);
        } else if (options["sort"].toString() == QStringLiteral("none")) {
             q.setSortingOption(Baloo::Query::SortNone);
        }
    }
    return q;
}
}

// Use extern "C" to avoid C++ name mangling
extern "C" {

    // Add the attribute to force public visibility of the symbol
    __attribute__((visibility("default")))
    const char* execute_baloo_query(const char* options_json) {
        std::lock_guard<std::mutex> guard(baloo_operation_mutex);
        Baloo::ResultIterator it = build_query(options_json).exec();
        QJsonArray results;

        while (it.next()) {
            QJsonObject result;
            result["path"] = it.filePath();
            result["id"] = QString::fromUtf8(it.documentId());
            results.append(result);
        }

        QJsonDocument responseDoc(results);
        static thread_local std::string output;
        output = responseDoc.toJson(QJsonDocument::Compact).toStdString();

        return output.c_str();
    }

    // The same query without JSON, which took more than half of the time
    // of a query with many results: each result is written as its document
    // id and its path, each one followed by a NUL byte (a path cannot
    // contain one). The length of the results is stored in *size. The
    // buffer is valid until the next call from the same thread.
    __attribute__((visibility("default")))
    const char* execute_baloo_query_raw(const char* options_json, size_t* size) {
        std::lock_guard<std::mutex> guard(baloo_operation_mutex);
        Baloo::ResultIterator it = build_query(options_json).exec();
        static thread_local std::string output;
        output.clear();

        while (it.next()) {
            output += it.documentId().toStdString();
            output.push_back('\0');
            output += it.filePath().toStdString();
            output.push_back('\0');
        }

        *size = output.size();
        return output.data();
    }
}

extern "C" {
    // Force visibility so ctypes can see it
    __attribute__((visibility("default")))
    const char* get_file_properties(const char* path) {
        std::lock_guard<std::mutex> guard(baloo_operation_mutex);
        QString filePath = QString::fromUtf8(path);

        // Detect MIME type
        QMimeDatabase mimeDb;
        QString mimeType = mimeDb.mimeTypeForFile(filePath).name();

        // Get extractors for that type
        KFileMetaData::ExtractorCollection extractors;
        QList<KFileMetaData::Extractor*> exList = extractors.fetchExtractors(mimeType);

        // Extract metadata
        KFileMetaData::SimpleExtractionResult result(filePath, mimeType);
        for (KFileMetaData::Extractor* ex : exList) {
            ex->extract(&result);
        }

        const auto props = result.properties();
        if (props.isEmpty()) return "";

        static thread_local std::string output;
        output = "";

        // Format the properties as a simple string: "Key:Value|Key:Value"
        for (auto it = props.constBegin(); it != props.constEnd(); ++it) {
            KFileMetaData::PropertyInfo pi(it.key());

            output += pi.name().toStdString() + ":" + it.value().toString().toStdString() + "|";
        }

        return output.c_str();
    }
}
