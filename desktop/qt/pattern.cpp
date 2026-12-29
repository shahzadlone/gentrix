#include "pattern.h"

#include <QDeadlineTimer>
#include <memory>
#define PCRE2_CODE_UNIT_WIDTH 16
#include <pcre2.h>

namespace {
struct Budget {
    QPromise<PatternResult> &promise;
    QDeadlineTimer deadline{500};
    unsigned steps = 0;
};

int check(pcre2_callout_block *, void *data)
{
    auto &budget = *static_cast<Budget *>(data);
    if ((++budget.steps & 4095) == 0 && (budget.promise.isCanceled() || budget.deadline.hasExpired()))
        return PCRE2_ERROR_CALLOUT;
    return 0;
}
}

// Work on implicitly shared immutable strings, never a document or a view.
// With PCRE2-16 offsets already index Qt's UTF-16 text. Disable \C so a
// match cannot split a surrogate pair, even when searching raw output.
void matchPattern(QPromise<PatternResult> &promise, QString pattern, QString text, Qt::CaseSensitivity mode)
{
    if (promise.isCanceled())
        return;
    auto fail = [&](QString message) { promise.addResult(PatternResult{{}, std::move(message)}); };
    Budget budget{promise};
    int error;
    PCRE2_SIZE offset;
    const auto options = PCRE2_UTF | PCRE2_UCP | PCRE2_NEVER_BACKSLASH_C | PCRE2_MULTILINE |
                         PCRE2_AUTO_CALLOUT | (mode == Qt::CaseInsensitive ? PCRE2_CASELESS : 0);
    std::unique_ptr<pcre2_code, decltype(&pcre2_code_free)> code(
        pcre2_compile(pattern.utf16(), pattern.size(), options, &error, &offset, nullptr), pcre2_code_free);
    if (!code)
        return fail(QString("Invalid regex at %1").arg(offset + 1));
    std::unique_ptr<pcre2_match_data, decltype(&pcre2_match_data_free)> match(
        pcre2_match_data_create(1, nullptr), pcre2_match_data_free);
    std::unique_ptr<pcre2_match_context, decltype(&pcre2_match_context_free)> context(
        pcre2_match_context_create(nullptr), pcre2_match_context_free);
    if (!match || !context)
        return fail("Regex unavailable");
    pcre2_set_callout(context.get(), check, &budget);
    pcre2_set_match_limit(context.get(), 500000);
    pcre2_set_depth_limit(context.get(), 512);
    pcre2_set_heap_limit(context.get(), 4096);
    PatternResult result;
    PCRE2_SIZE from = 0;
    const auto size = PCRE2_SIZE(text.size());
    while (from < size) {
        if (promise.isCanceled())
            return;
        // Validate the entire subject once. Subsequent starts are non-empty
        // match ends in the same immutable UTF string, never arbitrary bytes.
        const int rc = pcre2_match(code.get(), text.utf16(), size, from,
            PCRE2_NOTEMPTY | (from ? PCRE2_NO_UTF_CHECK : 0), match.get(), context.get());
        if (rc == PCRE2_ERROR_NOMATCH)
            break;
        if (rc < 0 || budget.deadline.hasExpired())
            return fail("Regex limit · Narrow the pattern");
        const auto *range = pcre2_get_ovector_pointer(match.get());
        if (range[0] < from || range[0] >= range[1] || range[1] > size)
            return fail("Unsupported match range");
        if (result.matches.size() == 65536)
            return fail("Over 65,536 matches · Narrow the pattern");
        result.matches.append({int(range[0]), int(range[1])});
        from = range[1];
    }
    promise.addResult(std::move(result));
}
