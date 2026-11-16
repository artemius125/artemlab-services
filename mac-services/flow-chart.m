#import "workspace.h"
#include <math.h>

static NSColor *ChartBlue(void) { return [NSColor colorWithCalibratedRed:.19 green:.44 blue:.73 alpha:1]; }
static NSColor *ChartGreen(void) { return [NSColor colorWithCalibratedRed:.18 green:.55 blue:.38 alpha:1]; }
static NSDictionary *ChartType(CGFloat size, BOOL bold, NSColor *color) {
    return [NSDictionary dictionaryWithObjectsAndKeys:bold?[NSFont boldSystemFontOfSize:size]:[NSFont systemFontOfSize:size],NSFontAttributeName,color,NSForegroundColorAttributeName,nil];
}
static NSString *ChartNumber(double value) {
    return [NSString stringWithFormat:value>=100?@"%.0f":value>=10?@"%.1f":@"%.2f",value];
}
static double ChartCeiling(double value) {
    double power=pow(10,floor(log10(MAX(.01,value))));double fraction=value/power;
    return (fraction<=1?1:fraction<=2?2:fraction<=5?5:10)*power;
}
@implementation FlowChart
-(void)setPoints:(NSArray*)data bars:(BOOL)b caption:(NSString*)title {
    [points release];points=[data copy];bars=b;[caption release];caption=[title copy];[self setNeedsDisplay:YES];
}
-(void)setResourceMode { singleSeries=YES;unitScale=1; }
-(void)setRangeStart:(double)start end:(double)end { rangeStart=start;rangeEnd=end; }
-(void)dealloc { if(tracking){[self removeTrackingArea:tracking];[tracking release];}[points release];[caption release];[super dealloc]; }
-(NSRect)plotRect { NSRect b=[self bounds];return NSMakeRect(53,28,MAX(1,b.size.width-68),MAX(1,b.size.height-70)); }
-(void)viewDidMoveToWindow { [super viewDidMoveToWindow];[[self window]setAcceptsMouseMovedEvents:YES]; }
-(void)updateTrackingAreas {
    [super updateTrackingAreas];
    if(tracking){[self removeTrackingArea:tracking];[tracking release];}
    tracking=[[NSTrackingArea alloc]initWithRect:NSZeroRect options:NSTrackingMouseMoved|NSTrackingMouseEnteredAndExited|NSTrackingActiveInKeyWindow|NSTrackingInVisibleRect owner:self userInfo:nil];
    [self addTrackingArea:tracking];
}
-(void)mouseEntered:(NSEvent*)event { [self mouseMoved:event]; }
-(void)mouseMoved:(NSEvent*)event { cursor=[self convertPoint:[event locationInWindow]fromView:nil];hovering=NSPointInRect(cursor,[self plotRect]);[self setNeedsDisplay:YES]; }
-(void)mouseExited:(NSEvent*)event { hovering=NO;[self setNeedsDisplay:YES]; }
-(void)drawRect:(NSRect)dirty {
    NSRect bounds=[self bounds],panel=NSInsetRect(bounds,.5,.5),plot=[self plotRect];
    BOOL cpu=singleSeries&&[caption hasPrefix:@"CPU"];BOOL network=!singleSeries&&!bars;
    NSColor *ink=[NSColor colorWithCalibratedWhite:.24 alpha:1],*muted=[NSColor colorWithCalibratedWhite:.44 alpha:1];
    NSColor *primary=singleSeries&&!cpu?[NSColor colorWithCalibratedRed:.45 green:.37 blue:.65 alpha:1]:ChartBlue();
    NSBezierPath *outline=[NSBezierPath bezierPathWithRoundedRect:panel xRadius:5 yRadius:5];
    [[NSColor whiteColor]set];[outline fill];
    [NSGraphicsContext saveGraphicsState];[outline addClip];
    NSGradient *header=[[[NSGradient alloc]initWithStartingColor:[NSColor colorWithCalibratedWhite:.94 alpha:1]endingColor:[NSColor colorWithCalibratedWhite:.985 alpha:1]]autorelease];
    [header drawInRect:NSMakeRect(0,bounds.size.height-32,bounds.size.width,32)angle:90];
    [[NSColor colorWithCalibratedWhite:.84 alpha:1]set];[NSBezierPath strokeLineFromPoint:NSMakePoint(0,bounds.size.height-32.5)toPoint:NSMakePoint(bounds.size.width,bounds.size.height-32.5)];
    [NSGraphicsContext restoreGraphicsState];
    [[NSColor colorWithCalibratedWhite:.72 alpha:1]set];[outline setLineWidth:1];[outline stroke];

    double maximum=1;for(NSDictionary *point in points)maximum=MAX(maximum,MAX([[point objectForKey:bars?@"value":@"in"]doubleValue],[[point objectForKey:@"out"]doubleValue]));
    double scale=singleSeries?1:(maximum>=1024?1024:1);double ceiling=ChartCeiling(maximum*1.08/scale)*scale;
    NSString *unit=cpu?@"%":singleSeries?@"МБ":scale==1?@"Б/с":@"КБ/с";
    NSString *name=cpu?@"Процессор":singleSeries?@"Память":@"Сетевой трафик";
    [name drawAtPoint:NSMakePoint(12,bounds.size.height-23)withAttributes:ChartType(12,YES,ink)];

    double first=rangeStart,last=rangeEnd;
    if(last<=first&&[points count]){first=[[[points objectAtIndex:0]objectForKey:@"t"]doubleValue];last=[[[points lastObject]objectForKey:@"t"]doubleValue];}
    NSDictionary *selected=[points lastObject];
    if(hovering&&[points count]){
        double wanted=first+(cursor.x-plot.origin.x)/plot.size.width*MAX(1,last-first),distance=HUGE_VAL;
        selected=nil;
        for(NSDictionary *point in points){double d=fabs([[point objectForKey:@"t"]doubleValue]-wanted);if(d<distance){distance=d;selected=point;}}
        if(distance>MAX(90,(last-first)/120))selected=nil;
    }
    NSDateFormatter *time=[[[NSDateFormatter alloc]init]autorelease];[time setDateFormat:@"HH:mm"];
    if(singleSeries){
        NSString *value=unit;
        if(hovering&&selected)value=[NSString stringWithFormat:@"%@ · %@ %@",[time stringFromDate:[NSDate dateWithTimeIntervalSince1970:[[selected objectForKey:@"t"]doubleValue]]],ChartNumber([[selected objectForKey:@"in"]doubleValue]),unit];
        else if(hovering)value=@"Нет измерения";
        NSDictionary *type=ChartType(hovering?12:11,hovering,hovering?primary:muted);NSSize size=[value sizeWithAttributes:type];
        [value drawAtPoint:NSMakePoint(bounds.size.width-size.width-12,bounds.size.height-23)withAttributes:type];
    }else{
        NSString *incoming=hovering&&selected?[NSString stringWithFormat:@"↓ %@",ChartNumber([[selected objectForKey:@"in"]doubleValue]/scale)]:hovering?@"Нет измерения":@"↓ Принято";
        NSString *outgoing=hovering&&selected?[NSString stringWithFormat:@"↑ %@ %@",ChartNumber([[selected objectForKey:@"out"]doubleValue]/scale),unit]:hovering?unit:[NSString stringWithFormat:@"↑ Передано · %@",unit];
        NSDictionary *inType=ChartType(11,NO,ChartBlue()),*outType=ChartType(11,NO,ChartGreen());
        NSSize inSize=[incoming sizeWithAttributes:inType],outSize=[outgoing sizeWithAttributes:outType];
        CGFloat x=bounds.size.width-outSize.width-12;
        [outgoing drawAtPoint:NSMakePoint(x,bounds.size.height-23)withAttributes:outType];x-=inSize.width+16;
        [incoming drawAtPoint:NSMakePoint(x,bounds.size.height-23)withAttributes:inType];
        if(hovering&&selected){NSString *stamp=[time stringFromDate:[NSDate dateWithTimeIntervalSince1970:[[selected objectForKey:@"t"]doubleValue]]];NSSize size=[stamp sizeWithAttributes:ChartType(10,NO,muted)];[stamp drawAtPoint:NSMakePoint(x-size.width-16,bounds.size.height-23)withAttributes:ChartType(10,NO,muted)];}
    }

    if(network){
        [[NSColor colorWithCalibratedRed:.971 green:.980 blue:.991 alpha:1]set];NSRectFill(NSMakeRect(plot.origin.x,NSMidY(plot),plot.size.width,plot.size.height/2));
        [[NSColor colorWithCalibratedRed:.965 green:.986 blue:.976 alpha:1]set];NSRectFill(NSMakeRect(plot.origin.x,plot.origin.y,plot.size.width,plot.size.height/2));
    }
    NSDictionary *axis=ChartType(10,NO,muted);
    for(int i=0;i<=2;i++){
        CGFloat y=floor(plot.origin.y+plot.size.height*i/2)+.5;
        [[NSColor colorWithCalibratedWhite:(network?i==1:i==0)?.82:.90 alpha:1]set];
        NSBezierPath *line=[NSBezierPath bezierPath];[line moveToPoint:NSMakePoint(plot.origin.x,y)];[line lineToPoint:NSMakePoint(NSMaxX(plot),y)];[line setLineWidth:.7];
        if(network?i!=1:i!=0){CGFloat dashes[]={2,3};[line setLineDash:dashes count:2 phase:0];}[line stroke];
        NSString *label=network?(i==1?@"0":ChartNumber(ceiling/scale)):(i?ChartNumber(ceiling*i/2/scale):@"0");NSSize size=[label sizeWithAttributes:axis];
        [label drawAtPoint:NSMakePoint(plot.origin.x-size.width-8,y-size.height/2)withAttributes:axis];
    }
    [NSGraphicsContext saveGraphicsState];NSRectClip(NSInsetRect(plot,-3,-3));
    if(![points count]){
        NSString *empty=@"За этот период измерений пока нет";NSSize size=[empty sizeWithAttributes:axis];
        [empty drawAtPoint:NSMakePoint(NSMidX(plot)-size.width/2,NSMidY(plot)-size.height/2)withAttributes:axis];
    }else if(network){
        CGFloat middle=NSMidY(plot),half=plot.size.height/2-3;
        for(NSDictionary*point in points){
            double t=[[point objectForKey:@"t"]doubleValue];
            CGFloat x=plot.origin.x+(t-first)/MAX(1,last-first)*plot.size.width;
            double duration=MAX(30,[[point objectForKey:@"gap_seconds"]doubleValue]/1.8);
            CGFloat width=MAX(2,MIN(9,plot.size.width*duration/MAX(1,last-first)*.72));
            for(int channel=0;channel<2;channel++){
                double rate=[[point objectForKey:channel?@"out":@"in"]doubleValue];
                if(rate<=0)continue;
                CGFloat height=MAX(1,rate/ceiling*half);
                NSRect bar=NSMakeRect(x-width/2,channel?middle-height:middle,width,height);
                NSColor*color=channel?ChartGreen():ChartBlue();
                NSGradient*fill=[[[NSGradient alloc]initWithStartingColor:[color colorWithAlphaComponent:.55]endingColor:color]autorelease];
                [fill drawInBezierPath:[NSBezierPath bezierPathWithRoundedRect:bar xRadius:1 yRadius:1]angle:channel?-90:90];
            }
        }
        // The two directions have their own lanes and share the same units/scale.
        [@"Приём" drawAtPoint:NSMakePoint(plot.origin.x+6,NSMaxY(plot)-15)withAttributes:ChartType(10,NO,ChartBlue())];
        [@"Передача" drawAtPoint:NSMakePoint(plot.origin.x+6,plot.origin.y+4)withAttributes:ChartType(10,NO,ChartGreen())];
    }else if(bars){
        CGFloat step=plot.size.width/[points count];NSUInteger i=0;
        for(NSDictionary *point in points){CGFloat height=[[point objectForKey:@"value"]doubleValue]/ceiling*plot.size.height;[primary set];[[NSBezierPath bezierPathWithRoundedRect:NSMakeRect(plot.origin.x+i*step+2,plot.origin.y,MAX(2,step-4),height)xRadius:2 yRadius:2]fill];i++;}
    }else{
        for(int channel=0;channel<(singleSeries?1:2);channel++){
            NSColor *color=channel?ChartGreen():primary;
            NSBezierPath *line=[NSBezierPath bezierPath],*area=[NSBezierPath bezierPath];
            BOOL begun=NO;double previous=0;NSString *session=nil;NSPoint end=NSZeroPoint;
            for(NSDictionary *point in points){
                double t=[[point objectForKey:@"t"]doubleValue],v=[[point objectForKey:channel?@"out":@"in"]doubleValue];
                NSPoint next=NSMakePoint(plot.origin.x+(t-first)/MAX(1,last-first)*plot.size.width,plot.origin.y+v/ceiling*plot.size.height);
                BOOL gap=!begun||(previous&&t-previous>MAX(90,[[point objectForKey:@"gap_seconds"]doubleValue]))||(session&&![[point objectForKey:@"session"]isEqual:session]);
                if(gap){
                    if(begun){[area lineToPoint:NSMakePoint(end.x,plot.origin.y)];[area closePath];}
                    [line moveToPoint:next];[area moveToPoint:NSMakePoint(next.x,plot.origin.y)];[area lineToPoint:next];begun=YES;
                }else{[line lineToPoint:next];[area lineToPoint:next];}
                if([points count]==1){[color set];[[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(next.x-2,next.y-2,4,4)]fill];}
                previous=t;session=[point objectForKey:@"session"];end=next;
            }
            if(begun){[area lineToPoint:NSMakePoint(end.x,plot.origin.y)];[area closePath];}
            NSGradient *fill=[[[NSGradient alloc]initWithStartingColor:[color colorWithAlphaComponent:.025]endingColor:[color colorWithAlphaComponent:.19]]autorelease];
            [NSGraphicsContext saveGraphicsState];[area addClip];[fill drawInRect:plot angle:90];[NSGraphicsContext restoreGraphicsState];
            [color set];[line setLineWidth:1.8];[line setLineJoinStyle:NSRoundLineJoinStyle];[line stroke];
        }
    }
    if(hovering&&selected){
        CGFloat x=plot.origin.x+([[selected objectForKey:@"t"]doubleValue]-first)/MAX(1,last-first)*plot.size.width;
        [[NSColor colorWithCalibratedWhite:.45 alpha:.55]set];NSBezierPath *cross=[NSBezierPath bezierPath];[cross moveToPoint:NSMakePoint(x,plot.origin.y)];[cross lineToPoint:NSMakePoint(x,NSMaxY(plot))];[cross setLineWidth:1];[cross stroke];
        for(int channel=0;channel<(singleSeries?1:2);channel++){
            CGFloat ratio=[[selected objectForKey:channel?@"out":@"in"]doubleValue]/ceiling;CGFloat y=network?NSMidY(plot)+(channel?-1:1)*ratio*(plot.size.height/2-3):plot.origin.y+ratio*plot.size.height;
            NSBezierPath *dot=[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(x-3,y-3,6,6)];[[NSColor whiteColor]set];[dot fill];[(channel?ChartGreen():primary)set];[dot setLineWidth:1.5];[dot stroke];
        }
    }
    [NSGraphicsContext restoreGraphicsState];
    if(last>first){
        [time setDateFormat:last-first<=86400?@"HH:mm":@"dd.MM HH:mm"];
        int count=plot.size.width<420?2:3;
        for(int i=0;i<count;i++){
            double fraction=(double)i/(count-1);NSString *label=[time stringFromDate:[NSDate dateWithTimeIntervalSince1970:first+(last-first)*fraction]];
            NSSize size=[label sizeWithAttributes:axis];CGFloat x=plot.origin.x+plot.size.width*fraction-size.width*(i==0?0:i==count-1?1:.5);
            [label drawAtPoint:NSMakePoint(x,9)withAttributes:axis];
        }
    }
}
@end
