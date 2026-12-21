* inv_sky130.sp -- Week 3 commercial variant: sky130 inverter VTC + transient in Synopsys HSPICE.
* Course: Agentic Chip Design, labs/commercial/week03_hspice. Our own deck; models are the open SKY130
* (Apache-2.0) tt BSIM4 models, pulled in by sky130_tt_hspice.inc (see that file and run.sh).
* Run:  hspice inv_sky130.sp -o inv     (results in inv.ms0 / inv.mt0 / inv.lis)
.option post=0 ingold=2 measform=3
.temp 27
.include 'sky130_tt_hspice.inc'

.param vdd=1.8 wn=0.65 wp=1.0 ln=0.15
* inverter = the transistor sizes of sky130_fd_sc_hd__inv_1 (Wn=0.65u, Wp=1.0u, L=0.15u)
xmn out in 0   0   sky130_fd_pr__nfet_01v8 w=wn l=ln
xmp out in vdd vdd sky130_fd_pr__pfet_01v8 w=wp l=ln
vdd vdd 0 vdd
vin in 0 pulse(0 vdd 100p 20p 20p 480p 1n)
cl  out 0 5f

* ---- DC transfer curve: switching threshold and small-signal gain ----
.dc vin 0 vdd 0.005
.measure dc vm   when v(out)=v(in)
.print dc v(out)
* VIL/VIH (unity-gain points) and peak gain are computed from the printed table by parse_hspice.py

* ---- transient: propagation delays into 5 fF ----
.tran 1p 2n
.measure tran tphl trig v(in) val='vdd/2' rise=1 targ v(out) val='vdd/2' fall=1
.measure tran tplh trig v(in) val='vdd/2' fall=1 targ v(out) val='vdd/2' rise=1
.measure tran tpd  param='(tphl+tplh)/2'
.end
