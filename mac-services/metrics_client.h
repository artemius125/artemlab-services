#import <Foundation/Foundation.h>
NSDictionary *ALMetricsRequest(NSString *action, NSString *label, NSDictionary *params);

NSDictionary *ALEngineStatus(void);
NSDictionary *ALWorkerStatus(NSNumber *pid);
