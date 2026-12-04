#include <errno.h>
#include <sys/stat.h>
#include <sys/types.h>
#include "board.h"

int _write(int fd, const char *buf, int len)
{
    HAL_UART_Transmit(&huart3, (const uint8_t *)buf, (uint16_t)len, HAL_MAX_DELAY);
    return len;
}

void *_sbrk(ptrdiff_t incr)
{
    extern char end, _estack, _Min_Stack_Size;
    static char *brk = &end;
    char *limit = &_estack - (uint32_t)&_Min_Stack_Size;
    if (brk + incr > limit) { errno = ENOMEM; return (void *)-1; }
    char *prev = brk;
    brk += incr;
    return prev;
}

int _close(int fd) { return -1; }
int _fstat(int fd, struct stat *st) { st->st_mode = S_IFCHR; return 0; }
int _isatty(int fd) { return 1; }
off_t _lseek(int fd, off_t off, int whence) { return 0; }
int _read(int fd, char *buf, int len) { return 0; }
int _getpid(void) { return 1; }
int _kill(int pid, int sig) { errno = EINVAL; return -1; }
void _exit(int status) { for (;;) { } }
