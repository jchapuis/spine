package com.example.server.model

import com.example.server.alg.scoring.ScoringOutput
import com.example.server.repository.RouteRow

case class ScoredCandidate(output: ScoringOutput, row: RouteRow)
