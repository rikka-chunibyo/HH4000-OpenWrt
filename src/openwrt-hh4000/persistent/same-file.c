/* SPDX-License-Identifier: GPL-2.0-only */
#include <fcntl.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

/* The vendor rescue BusyBox lacks cmp, stat and readlink. */
static int same_links(const char *a, const char *b)
{
    char left[4096], right[4096];
    ssize_t left_len = readlink(a, left, sizeof(left));
    ssize_t right_len = readlink(b, right, sizeof(right));

    return left_len >= 0 && left_len < (ssize_t)sizeof(left) &&
           left_len == right_len && memcmp(left, right, left_len) == 0;
}

static int same_data(const char *a, const char *b)
{
    char left[4096], right[4096];
    int same = 0;
    int left_fd = open(a, O_RDONLY | O_NOFOLLOW);
    int right_fd = open(b, O_RDONLY | O_NOFOLLOW);

    if (left_fd >= 0 && right_fd >= 0) {
        for (;;) {
            ssize_t left_len = read(left_fd, left, sizeof(left));
            ssize_t right_len = read(right_fd, right, sizeof(right));

            if (left_len < 0 || left_len != right_len ||
                memcmp(left, right, left_len) != 0)
                break;
            if (left_len == 0) {
                same = 1;
                break;
            }
        }
    }
    if (left_fd >= 0)
        close(left_fd);
    if (right_fd >= 0)
        close(right_fd);
    return same;
}

static int link_stat(const char *path, struct stat *info)
{
#if defined(__arm__) && !defined(__aarch64__)
    /* ARM32 rescue glibc uses the original time32 stat layout. */
    extern int __lxstat(int, const char *, struct stat *);
    return __lxstat(3, path, info);
#else
    return lstat(path, info);
#endif
}

int main(int argc, char **argv)
{
    struct stat a, b;

    if (argc == 2) {
        /* Overlay directories carrying metadata can hide the lower entry. */
        return link_stat(argv[1], &a) || !S_ISDIR(a.st_mode) ||
               llistxattr(argv[1], NULL, 0) != 0;
    }
    if (argc != 3)
        return 2;
    if (link_stat(argv[1], &a) || link_stat(argv[2], &b) ||
        a.st_mode != b.st_mode || a.st_size != b.st_size ||
        a.st_uid != b.st_uid || a.st_gid != b.st_gid ||
        llistxattr(argv[1], NULL, 0) != 0)
        return 1;
    if (S_ISLNK(a.st_mode))
        return !same_links(argv[1], argv[2]);
    if (S_ISREG(a.st_mode))
        return !same_data(argv[1], argv[2]);
    return 1;
}
