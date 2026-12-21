# MDX v2.1 optional CSV/USB protocol
import sys, gc

def emit(g):
    a = g["measurement"]()
    print("DATA,"+",".join([("" if x is None else str(x)) for x in a]))

def stream(g):
    g["reset"]()
    print("type,seq,device_ms,raw_counts,span_counts,weight_kg,noise_kg,window_span_kg,status,zero_counts,counts_per_kg,cal_gen,error")
    try:
        while True:
            emit(g)
    except KeyboardInterrupt:
        pass
    finally:
        g["clk"](0)

def run(g):
    gc.collect()
    g["reset"]()
    print("OK,READY,2,"+sys.platform)
    try:
        while True:
            try:
                a = input().strip().upper().split()
                if a==["READ"]:
                    emit(g)
                elif a==["STATUS"]:
                    g["status"]()
                elif a==["TARE"]:
                    g["tare"]()
                elif len(a)==2 and a[0]=="CAL":
                    g["calibrate"](float(a[1]))
                elif a==["EXIT"]:
                    print("OK,EXIT")
                    return
                elif a:
                    print("ERR,Unknown command")
            except (ValueError,OSError) as e:
                g["hist"][:] = []
                print("ERR,"+str(e).replace(",",";"))
    except (KeyboardInterrupt,EOFError):
        pass
    finally:
        g["clk"](0)
