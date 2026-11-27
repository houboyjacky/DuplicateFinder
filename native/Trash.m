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

int volume_uuid(const char *path, char *buffer, size_t capacity) {
    @autoreleasepool {
        NSURL *url = [NSURL fileURLWithFileSystemRepresentation:path
                                                    isDirectory:YES
                                                  relativeToURL:nil];
        NSString *uuid = nil;
        if (![url getResourceValue:&uuid forKey:NSURLVolumeUUIDStringKey error:NULL] || !uuid.length) {
            return 0;
        }
        int length = snprintf(buffer, capacity, "%s", uuid.UTF8String);
        return length > 0 && (size_t)length < capacity;
    }
}
