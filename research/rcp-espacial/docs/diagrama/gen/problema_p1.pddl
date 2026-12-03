(define (problem paro-p1) (:domain rcp)
  (:objects p1 - paciente a - ayudante b - ayudante l-p1 l-a l-b l-dea - lugar)
  (:init (en p1 l-p1) (en a l-a) (libre a) (en b l-b) (libre b) (dea-en l-dea))
  ; a esta a 2,7 m de p1
  ; b esta a 2,6 m de p1
  ; el DEA esta a 2,4 m de p1
  (:goal (and (avisados) (comprimiendo p1) (dea-junto p1))))
