package com.corezyn.pureh2o.admin

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.fragment.app.Fragment

class AdminTechniciansFragment : Fragment() {

    private lateinit var techContainer: LinearLayout
    private lateinit var progressBar: ProgressBar

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View? {
        val view = inflater.inflate(R.layout.fragment_admin_technicians, container, false)
        techContainer = view.findViewById(R.id.techListContainer)
        progressBar = view.findViewById(R.id.techProgressBar)

        loadTechnicians()
        return view
    }

    private fun loadTechnicians() {
        progressBar.visibility = View.VISIBLE
        techContainer.removeAllViews()

        AdminApiClient.fetchTechnicians { success, error, list ->
            progressBar.visibility = View.GONE
            if (success) {
                if (list.isEmpty()) {
                    val emptyTv = TextView(requireContext()).apply {
                        text = "No technicians registered."
                        setPadding(32, 64, 32, 64)
                        textAlignment = View.TEXT_ALIGNMENT_CENTER
                    }
                    techContainer.addView(emptyTv)
                    return@fetchTechnicians
                }

                for (tech in list) {
                    val card = layoutInflater.inflate(R.layout.item_technician, techContainer, false)
                    card.findViewById<TextView>(R.id.techName).text = tech.name
                    card.findViewById<TextView>(R.id.techPhone).text = "Phone: ${tech.phone}"
                    card.findViewById<TextView>(R.id.techSkills).text = tech.skills
                    card.findViewById<TextView>(R.id.techStatus).text = if (tech.isActive) "Active" else "Inactive"
                    techContainer.addView(card)
                }
            } else {
                Toast.makeText(requireContext(), error ?: "Failed to load technicians", Toast.LENGTH_SHORT).show()
            }
        }
    }
}
