# MDX v2.1 calibration storage
# generation, zero, factor, tare noise, reference kg
cal = [0,None,None,0,None]
slot = -1

def field(x):
    return "" if x is None else str(x)

def check(s):
    n = 0
    for c in s:
        n = (n*31+ord(c))%65521
    return n

def load():
    global cal, slot
    for i in (0,1):
        try:
            with open("/scale_cal_%d.txt"%i) as f:
                s = f.read(256).strip()
            p,c = s.rsplit(",",1)
            v,g,z,k,n,r = p.split(",")
            if v!="2" or check(p)!=int(c):
                continue
            g,z,n = int(g),int(z),int(n)
            k,r = float(k) if k else None,float(r) if r else None
            if (g>cal[0] and -8388608<z<8388607 and 0<=n<=16777215
                and ((k is None and r is None) or
                     (k is not None and r is not None and
                      0.000001<=abs(k)<=1e9 and 0<r<1000))):
                cal,slot = [g,z,k,n,r],i
        except (OSError,ValueError):
            pass

def save(z,k,n,r):
    global cal,slot
    i = 1 if slot==0 else 0
    g = cal[0]+1
    p = "2,%d,%d,%s,%d,%s"%(g,z,field(k),n,field(r))
    p += ","+str(check(p))
    fn = "/scale_cal_%d.txt"%i
    with open(fn,"w") as f:
        f.write(p+"\n")
    import os
    if hasattr(os,"sync"):
        os.sync()
    with open(fn) as f:
        if f.read(256).strip()!=p:
            raise OSError("Save failed")
    cal,slot = [g,z,k,n,r],i


load()
