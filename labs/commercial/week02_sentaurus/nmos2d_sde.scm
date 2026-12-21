; nmos2d_sde.scm -- Week 2 commercial variant: 2-D bulk nMOSFET structure + mesh in Sentaurus Structure Editor.
; Course: Agentic Chip Design (labs/commercial/week02_sentaurus). Our own minimal deck, written for teaching.
; Run (batch, no GUI):   sde -e -l nmos2d_sde.scm        -> nmos2d_msh.tdr
; Coordinates: X lateral [um], Y depth [um] (silicon at Y >= 0, oxide/gate at Y < 0).
; Edit the parameters below (or let an agent edit them -- see docs/commercial-tools.md, Week 8+).
(sde:clear)
(define Lg   0.15)    ; gate length [um]
(define Lsd  0.25)    ; source / drain contact region length [um]
(define Tox  0.004)   ; gate-oxide thickness [um] (4 nm)
(define Hsub 0.6)     ; substrate depth [um]
(define Na   5e17)    ; substrate boron [cm^-3]
(define Nsd  1e20)    ; S/D arsenic peak [cm^-3]
(define Xj   0.05)    ; S/D junction depth [um]

(define X0 0.0) (define Xg1 Lsd) (define Xg2 (+ Lsd Lg)) (define X3 (+ Lg (* 2 Lsd)))
(sdegeo:set-default-boolean "ABA")
(sdegeo:create-rectangle (position X0 0 0) (position X3 Hsub 0) "Silicon" "R.Sub")
(sdegeo:create-rectangle (position Xg1 (- Tox) 0) (position Xg2 0 0) "SiO2" "R.Gox")

; contacts: metal gate on top of the oxide (work function set in sdevice), S/D on the silicon surface
(sdegeo:insert-vertex (position (* 0.5 Lsd) 0 0))
(sdegeo:insert-vertex (position (- X3 (* 0.5 Lsd)) 0 0))
(sdegeo:set-contact (find-edge-id (position (* 0.25 Lsd) 0 0)) "source")
(sdegeo:set-contact (find-edge-id (position (- X3 (* 0.25 Lsd)) 0 0)) "drain")
(sdegeo:set-contact (find-edge-id (position (* 0.5 (+ Xg1 Xg2)) (- Tox) 0)) "gate")
(sdegeo:set-contact (find-edge-id (position (* 0.5 X3) Hsub 0)) "substrate")

; doping: uniform p-substrate + Gaussian n+ source/drain from surface lines that stop at the gate edges
(sdedr:define-constant-profile "C.Sub" "BoronActiveConcentration" Na)
(sdedr:define-constant-profile-region "P.Sub" "C.Sub" "R.Sub")
(sdedr:define-refeval-window "L.S" "Line" (position -1 0 0) (position Xg1 0 0))
(sdedr:define-refeval-window "L.D" "Line" (position Xg2 0 0) (position (+ X3 1) 0 0))
(sdedr:define-gaussian-profile "G.SD" "ArsenicActiveConcentration"
  "PeakPos" 0 "PeakVal" Nsd "ValueAtDepth" Na "Depth" Xj "Gauss" "Factor" 0.3)
(sdedr:define-analytical-profile-placement "P.S" "G.SD" "L.S" "Positive" "NoReplace" "Eval")
(sdedr:define-analytical-profile-placement "P.D" "G.SD" "L.D" "Positive" "NoReplace" "Eval")

; mesh: coarse everywhere, refined on doping gradients, fine in the channel and oxide
(sdedr:define-refinement-size "S.Sub" 0.05 0.05 0.004 0.004)
(sdedr:define-refinement-function "S.Sub" "DopingConcentration" "MaxTransDiff" 1)
(sdedr:define-refinement-function "S.Sub" "MaxLenInt" "Silicon" "SiO2" 0.0005 1.4 "DoubleSide")
(sdedr:define-refinement-region "R.SubRef" "S.Sub" "R.Sub")
(sdedr:define-refinement-size "S.Gox" 0.01 (/ Tox 4) 0.005 (/ Tox 8))
(sdedr:define-refinement-region "R.GoxRef" "S.Gox" "R.Gox")
(sdedr:define-refeval-window "W.Ch" "Rectangle" (position (- Xg1 0.03) 0 0) (position (+ Xg2 0.03) 0.03 0))
(sdedr:define-refinement-size "S.Ch" 0.005 0.002 0.002 0.0005)
(sdedr:define-refinement-placement "R.ChRef" "S.Ch" "W.Ch")

(sde:build-mesh "nmos2d")
