"""Procedural sound design and hard pitch correction (no remote service)."""
import numpy as np


def synth(seconds=1.2, dark=False, rate=24000):
    n=max(1,int(rate*seconds)); t=np.arange(n,dtype=np.float64)/rate; rng=np.random.default_rng(42)
    envelope=np.clip(np.minimum(t*7,(seconds-t)*2.5),0,1)
    if dark:
        a=(.30*np.sin(2*np.pi*54.9*t+.8*np.sin(2*np.pi*.17*t))+.22*np.sin(2*np.pi*56.1*t)+.18*np.sin(2*np.pi*82.4*t)+.10*np.sin(2*np.pi*110*t))
        pulse=(.4+.6*np.maximum(0,np.sin(2*np.pi*.8*t))**4); noise=rng.normal(0,.1,n); a=(a*pulse+noise)*(.65+.35*t/max(seconds,.1))
    else:
        a=np.zeros(n)
        for i,f in enumerate((293.66,440.,587.33,880.)):
            u=t-i*.08; a+=np.where(u>=0,np.sin(2*np.pi*f*u)*np.exp(-np.maximum(u,0)*5),0)*.20
    return (np.clip(a*envelope,-.95,.95)*14000).astype('<i2').tobytes()


def pitch_track(frame,rate):
    # Normalized autocorrelation on downsampled voice; silence/noise is unvoiced.
    x=np.asarray(frame,dtype=float)[::2]; x=x-x.mean(); r=rate/2
    if np.sqrt(np.mean(x*x))<.008: return None
    low=max(2,int(r/450)); high=min(int(r/65),len(x)//2)
    if high<=low: return None
    corr=np.correlate(x,x,mode='full')[len(x)-1:]; scores=[]
    for lag in range(low,high+1):
        den=np.sqrt(np.dot(x[:-lag],x[:-lag])*np.dot(x[lag:],x[lag:]))+1e-10; scores.append(corr[lag]/den)
    scores=np.asarray(scores); peak=np.max(scores)
    if peak<.58: return None
    choices=np.flatnonzero((scores[1:-1]>=scores[:-2])&(scores[1:-1]>=scores[2:])&(scores[1:-1]>=max(.58,peak*.88)))+1
    k=int(choices[0] if choices.size else np.argmax(scores)); lag=low+k
    if 0<k<len(scores)-1:
        denom=scores[k-1]-2*scores[k]+scores[k+1]
        if abs(denom)>1e-8: lag+=float(np.clip(.5*(scores[k-1]-scores[k+1])/denom,-.5,.5))
    return r/lag


def hard_tune(pcm,rate=24000):
    """Quantize voiced frames to C minor, shift overlapping grains and add chorus.
    This is a deliberately robotic effect, not a studio-grade pitch editor.
    """
    x=np.frombuffer(pcm[:len(pcm)//2*2],dtype='<i2').astype(float)/32768
    if len(x)<64: return pcm
    width=max(256,int(rate*.06)); hop=width//4; half=width//2; pad=width*2
    src=np.pad(x,(pad,pad)); out=np.zeros(len(src)); weights=np.zeros(len(src)); win=np.hanning(width); offsets=np.arange(width)-half
    notes=np.array([i for i in range(24,96) if i%12 in (0,2,3,5,7,8,10)])
    for center in range(pad,pad+len(x)+hop,hop):
        lo=center-half; hi=lo+width; frame=src[lo:hi]; f=pitch_track(frame,rate)
        ratio=1.
        if f:
            midi=69+12*np.log2(f/440); nearest=notes[np.argmin(np.abs(notes-midi))]; target=440*2**((nearest-69)/12); ratio=float(np.clip(target/f,.75,1.35))
        idx=center+offsets*ratio; grain=np.interp(idx,np.arange(lo-width//2,hi+width//2),src[lo-width//2:hi+width//2]); out[lo:hi]+=grain*win; weights[lo:hi]+=win
    y=out[pad:pad+len(x)]/np.maximum(weights[pad:pad+len(x)],1e-5)
    delay=max(1,int(rate*.024)); chorus=np.pad(y,(delay,0))[:len(y)]; t=np.arange(len(y))/rate
    y=.82*y+.18*chorus*(.65+.35*np.sin(2*np.pi*3*t)); y=np.tanh(y*2.8)*.72
    return (np.clip(y,-1,1)*32767).astype('<i2').tobytes()


def convert(pcm, source_rate, target_rate, channels=1, kind='Int16'):
    x=np.frombuffer(pcm[:len(pcm)//2*2],dtype='<i2').astype(float)/32768
    if len(x) and source_rate!=target_rate:
        x=np.interp(np.arange(max(1,round(len(x)*target_rate/source_rate)))*source_rate/target_rate,np.arange(len(x)),x)
    x=np.repeat(x,max(1,channels)); x=np.clip(x,-1,1)
    return {'Int16':lambda:(x*32767).astype('<i2').tobytes(),'Int32':lambda:(x*2147483647).astype('<i4').tobytes(),'Float':lambda:x.astype('<f4').tobytes(),'UInt8':lambda:((x+1)*127.5).astype('u1').tobytes()}[kind]()
