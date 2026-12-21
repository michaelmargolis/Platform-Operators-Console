# MDX v2.1, low-memory XIAO SAMD21/RP2040.
# Import from device; never tare on boot.
import sys, machine, gc
from time import ticks_ms, ticks_diff, sleep_ms, sleep_us
pins = (2,4) if sys.platform == "samd" else (26,27)
if sys.platform not in ("samd","rp2"):
    raise ValueError("Unsupported board")
dt = machine.Pin(pins[0], machine.Pin.IN, machine.Pin.PULL_UP)
clk = machine.Pin(pins[1], machine.Pin.OUT, value=0)
STABLE_KG = 0.2
gc.collect()
import scale_cal_v2 as cfg
hist = []
seq = 0

def reset():
    hist[:] = []
    clk(1)
    sleep_ms(1)
    clk(0)
    sleep_ms(500)

def read():
    t = ticks_ms()
    while dt():
        if ticks_diff(ticks_ms(),t)>=1000:
            raise OSError("DT high")
        sleep_ms(1)
    n = 0
    irq = machine.disable_irq()
    try:
        for i in range(24):
            clk(1)
            sleep_us(1)
            clk(0)
            n = (n<<1)|dt()
        clk(1)
        sleep_us(1)
        clk(0)
        sleep_us(1)
        ready = dt()
    finally:
        clk(0)
        machine.enable_irq(irq)
    if not ready:
        raise OSError("DT stuck low")
    if n==0x800000 or n==0x7fffff:
        raise OSError("ADC saturated")
    return n-0x1000000 if n&0x800000 else n

def group(n):
    read()
    a = []
    for i in range(n):
        a.append(read())
    a.sort()
    return a

def sample():
    hist[:] = []
    read()
    sleep_ms(450)
    a = group(12)
    return sum(a[2:10])//8,a[-1]-a[0]

def tare():
    z,n = sample()
    k = cfg.cal[2]
    if k is not None and n/abs(k)>STABLE_KG:
        raise ValueError("Unstable tare")
    cfg.save(z,k,n,cfg.cal[4])
    hist[:] = []
    print("OK,TARE,%d,%d,%d"%(z,n,cfg.cal[0]))

def calibrate(kg):
    z,n = cfg.cal[1],cfg.cal[3]
    if z is None or not 0<kg<1000:
        raise ValueError("Tare empty first")
    a,s = sample()
    d = a-z
    if abs(d)<=10*max(1,s,n):
        raise ValueError("Small/unstable change")
    k = d/kg
    if max(s,n)/abs(k)>STABLE_KG or not 0.000001<=abs(k)<=1e9:
        raise ValueError("Unstable/invalid calibration")
    cfg.save(z,k,n,kg)
    hist[:] = []
    print("OK,CAL,%s,%s,%d"%(k,kg,cfg.cal[0]))

def status():
    g,z,k,n,r = cfg.cal
    print("OK,STATUS,2,%s,%s,%s,%s,%s,%d,%s"%(
        sys.platform,"CALIBRATED" if k is not None else "UNCALIBRATED",
        cfg.field(z),cfg.field(k),cfg.field(r),g,STABLE_KG))

def measurement():
    global seq
    seq += 1
    g,z,k,n,r = cfg.cal
    raw = span = kg = noise = window = None
    state,err = "INVALID",""
    try:
        start = ticks_ms()
        a = group(5)
        raw,span = a[2],a[4]-a[0]
        delay = 250-ticks_diff(ticks_ms(),start)
        if delay>0:
            sleep_ms(delay)
        t = ticks_ms()
        if k is None:
            state = "UNCALIBRATED"
        else:
            kg,noise = (raw-z)/k,span/abs(k)
            if hist and ticks_diff(t,hist[-1][0])>1500:
                hist[:] = []
            hist.append((t,a[0],a[4]))
            while len(hist)>1 and ticks_diff(t,hist[1][0])>=2000:
                hist.pop(0)
            if len(hist)>12:
                hist.pop(0)
            lo,hi = a[0],a[4]
            for _,x,y in hist:
                lo,hi = min(lo,x),max(hi,y)
            window = (hi-lo)/abs(k)
            state = "WARMING"
            if len(hist)>=3 and ticks_diff(t,hist[0][0])>=2000:
                state = "STABLE" if window<=STABLE_KG else "UNSTABLE"
    except OSError as e:
        err = str(e).replace(",",";")
        raw = span = kg = noise = window = None
        reset()
    return (seq,ticks_ms(),raw,span,kg,noise,window,state,z,k,g,err)

def live():
    reset()
    try:
        while True:
            a = measurement()
            if a[4] is None:
                print(a[7],"raw",a[2],"span",a[3],a[11])
            else:
                print("%.3f kg noise %.3f kg %s raw %d"%(a[4],a[5],a[7],a[2]))
    except KeyboardInterrupt:
        pass
    finally:
        clk(0)

def csv_live():
    gc.collect()
    import scale_usb_v2
    scale_usb_v2.stream(globals())

def usb():
    gc.collect()
    import scale_usb_v2
    scale_usb_v2.run(globals())

gc.collect()
if __name__=="__main__":
    status()
    live()
