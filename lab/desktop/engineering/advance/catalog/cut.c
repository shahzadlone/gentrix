// Test-only barrier for one disposable workbench process; never open the store here.
#define _GNU_SOURCE
#include <defra.h>
#include <dlfcn.h>
#include <unistd.h>

static void barrier(char point) {
    if (write(STDOUT_FILENO, &point, 1) != 1)
        _exit(2);
    for (;;)
        pause(); // The parent kills this coordinator without a reply or clean close.
}

FfiResult commit_txn(uintptr_t node, const char *id) {
    FfiResult (*commit)(uintptr_t, const char *) = dlsym(RTLD_NEXT, "commit_txn");
    const char *cut = getenv("CATALOG_CUT");
    if (!commit || !cut)
        _exit(3);
    if (*cut == 'B')
        barrier('B');
    FfiResult result = commit(node, id);
    if (*cut == 'A' && result.status == 0)
        barrier('A');
    return result;
}
