package com.gihostings.pureh20

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Toast
import androidx.fragment.app.Fragment
import com.gihostings.pureh20.databinding.FragmentSignupBinding
import java.util.concurrent.Executors

class SignupFragment : Fragment() {
    private var _binding: FragmentSignupBinding? = null
    private val binding get() = _binding!!
    private val executor = Executors.newSingleThreadExecutor()

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentSignupBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        binding.btnBack.setOnClickListener {
            (activity as? MainActivity)?.showLogin()
        }

        binding.btnSubmit.setOnClickListener {
            val username = binding.etClientName.text.toString().trim()
            val email = binding.etEmail.text.toString().trim()
            val phone = binding.etPhone.text.toString().trim()
            val address = binding.etAddress.text.toString().trim()
            val password = binding.etPassword.text.toString()

            if (username.isBlank() || phone.isBlank() || address.isBlank() || password.isBlank()) {
                binding.tvStatus.text = "Name, phone, address, and password are required."
                return@setOnClickListener
            }

            performSignup(username, email, phone, address, password)
        }
    }

    private fun performSignup(username: String, email: String, phone: String, address: String, password: String) {
        binding.progressBar.visibility = View.VISIBLE
        binding.btnSubmit.isEnabled = false
        binding.btnBack.isEnabled = false
        binding.tvStatus.text = "Creating account..."

        executor.execute {
            try {
                val response = ApiClient.register(username, email, password, phone, address)
                val message = response.optString("message", "Registration successful. Wait for admin approval.")
                
                activity?.runOnUiThread {
                    binding.progressBar.visibility = View.GONE
                    Toast.makeText(context, message, Toast.LENGTH_SHORT).show()
                    (activity as? MainActivity)?.showLogin()
                }
            } catch (error: Exception) {
                activity?.runOnUiThread {
                    binding.progressBar.visibility = View.GONE
                    binding.btnSubmit.isEnabled = true
                    binding.btnBack.isEnabled = true
                    binding.tvStatus.text = "Signup failed: ${error.message}"
                }
            }
        }
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
