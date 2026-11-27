#import <Foundation/Foundation.h>
#include <stdio.h>

int move_to_trash(const char *path, char *message, size_t capacity) {
    @autoreleasepool {
        NSURL *url = [NSURL fileURLWithFileSystemRepresentation:path
                                                    isDirectory:NO
                                                  relativeToURL:nil];
        NSError *error = nil;
        if ([NSFileManager.defaultManager trashItemAtURL:url
                                       resultingItemURL:nil
                                                  error:&error]) {
            return 1;
        }
        snprintf(message, capacity, "%s", error.localizedDescription.UTF8String ?: "無法移到垃圾桶");
        return 0;
    }
}
