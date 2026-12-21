* nmos2d_idvg_des.cmd -- Week 2 commercial variant: Id-Vg of the 2-D nMOSFET in Sentaurus Device.
* Course: Agentic Chip Design (labs/commercial/week02_sentaurus). Our own minimal deck.
* Run (batch):  sdevice nmos2d_idvg_des.cmd      (needs nmos2d_msh.tdr from sde)
* Output: idvg_lin_des.plt (Vd = 0.05 V sweep) -- parse with extract_vt_ss.py
File {
  Grid    = "nmos2d_msh.tdr"
  Current = "idvg_lin"
  Plot    = "idvg_lin"
  Output  = "idvg_lin"
}
Electrode {
  { Name="source"    Voltage=0.0 }
  { Name="drain"     Voltage=0.0 }
  { Name="gate"      Voltage=-0.3 WorkFunction=4.10 }   * n+-poly-like metal gate
  { Name="substrate" Voltage=0.0 }
}
Physics {
  Mobility( DopingDependence HighFieldSaturation Enormal(Lombardi) )
  EffectiveIntrinsicDensity( OldSlotboom )
  Recombination( SRH )
}
Plot { eDensity hDensity ElectricField/Vector Potential Doping eCurrent/Vector }
Math { Extrapolate Derivatives RelErrControl Digits=5 Iterations=20 Notdamped=50 Method=Blocked SubMethod=Pardiso }
Solve {
  Poisson
  Coupled { Poisson Electron Hole }
  Quasistationary( InitialStep=0.1 MaxStep=0.5 MinStep=1e-5
                   Goal { Name="drain" Voltage=0.05 } ) { Coupled { Poisson Electron Hole } }
  Quasistationary( InitialStep=0.01 MaxStep=0.02 MinStep=1e-5
                   Goal { Name="gate" Voltage=1.8 } ) { Coupled { Poisson Electron Hole } }
}
